"""Workspace-bound upload keys and URL credential redaction (follow-up sdc2).

Before this fix an upload's object key carried no workspace
(``data-sources/<uuid>.<ext>``), so a DataSource row forged before the
location checks (DC-1) could still name another tenant's real upload and
every reader accepted it. Upload keys are now
``data-sources/<workspace_id>/<uuid>.<ext>`` and every read, delete and
purge checks the key's workspace against the requesting row's.

Legacy un-prefixed keys keep working for their owner: the workspace of the
earliest upload row naming the object (a forger cannot name an object
before its upload row exists).

Also covered: the one-off integrity report and redaction of credentials in
``url``-style values (userinfo and token-like query parameters).
"""

from __future__ import annotations

import io
import logging
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from test_security_datasources import (
    _CSV,
    _admin,
    _other_tenant,
    _upload,
    _ws,
)
from test_security_datasources import client as _client_fixture

# The throwaway-DB ``client`` fixture of the DC tests, reused as is.
client = _client_fixture

_VICTIM_CSV = b"salary,ssn\n100,111-22-3333\n200,444-55-6666\n"


def _upload_victim(client: TestClient, headers: dict, ws_id: str) -> dict:
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload",
        headers=headers,
        data={"name": "victim"},
        files={"file": ("victim.csv", io.BytesIO(_VICTIM_CSV), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _insert_ds(ws_id: str, kind: str, config: dict, *, created_at: datetime | None = None) -> str:
    """Insert a DataSource row directly: an upload row, or one forged pre-fix."""
    from pycaret_server.db import DataSource, Workspace
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        ws = db.get(Workspace, ws_id)
        ds = DataSource(
            workspace_id=ws_id,
            name=f"row-{uuid.uuid4().hex[:6]}",
            kind=kind,
            config=config,
            created_by=ws.created_by,
        )
        if created_at is not None:
            ds.created_at = created_at
        db.add(ds)
        db.commit()
        return ds.id


def _experiment(ws_id: str) -> tuple[str, str]:
    """A project + experiment in ``ws_id``; returns ``(experiment_id, user_id)``."""
    from pycaret_server.db import Experiment, Project, Workspace
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        ws = db.get(Workspace, ws_id)
        p = Project(workspace_id=ws_id, name=f"p-{uuid.uuid4().hex[:6]}", created_by=ws.created_by)
        db.add(p)
        db.flush()
        e = Experiment(
            project_id=p.id,
            name="e",
            task="classification",
            target="b",
            setup_params={},
            created_by=ws.created_by,
        )
        db.add(e)
        db.commit()
        return e.id, ws.created_by


def _run_with_snapshot(experiment_id: str, snapshot: dict) -> str:
    from pycaret_server.db import Experiment, Run
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        r = Run(
            experiment_id=experiment_id,
            status="queued",
            snapshot=snapshot,
            created_by=db.get(Experiment, experiment_id).created_by,
        )
        db.add(r)
        db.commit()
        return r.id


def _assert_refused_everywhere(
    client: TestClient, headers: dict, ws_a: str, forged_id: str, path: str
) -> None:
    """Every read path of workspace A refuses a row naming B's upload."""
    from pycaret_server.api.pipeline_specs import _execute_frame
    from pycaret_server.api.plots import _load_dataset_frame
    from pycaret_server.api.runs import _spec_data_fields_from_run
    from pycaret_server.db import DataSource, Experiment, Run
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.dispatch import dispatch_run
    from pycaret_server.runs.plans import load_csv

    # Profile (the EDA dashboard) and refresh (the driver's introspect).
    r = client.get(f"/api/v1/data-sources/{forged_id}/profile", headers=headers)
    assert r.status_code >= 400, r.text
    assert "111-22-3333" not in r.text and "salary" not in r.text
    r = client.post(f"/api/v1/data-sources/{forged_id}/refresh", headers=headers)
    assert r.status_code >= 400, r.text
    assert "111-22-3333" not in r.text and "salary" not in r.text

    exp_id, user_id = _experiment(ws_a)
    with sess_mod.session_factory() as db:
        # EDA plots.
        assert _load_dataset_frame({"data_source_id": forged_id}, db) is None

        # The upload reader itself, with the row's workspace.
        from pycaret_server.datasources.base import DatasourceDriverError
        from pycaret_server.datasources.uploads import read_upload_bytes

        ds = db.get(DataSource, forged_id)
        with pytest.raises(DatasourceDriverError):
            read_upload_bytes(ds.config, workspace_id=ws_a, db=db)

        # Training runs: dispatch, Pipeline Studio's pre-flight frame, and the
        # loader used by drift references.
        from pycaret_server.api.schemas import PipelineSpecExecuteRequest, RunCreate

        experiment = db.get(Experiment, exp_id)
        with pytest.raises(HTTPException) as exc:
            dispatch_run(
                db,
                experiment,
                RunCreate(plan="setup", data_source_id=forged_id),
                user_id=user_id,
            )
        assert exc.value.status_code == 400
        assert (
            _execute_frame(db, experiment, PipelineSpecExecuteRequest(data_source_id=forged_id))
            is None
        )
        with pytest.raises(ValueError):
            load_csv(path, workspace_id=ws_a, db=db)

    # Follow-on actions (tune / ensemble) of a run whose snapshot names it,
    # and the worker's run handler.
    for snap in ({"data_source_path": path}, {"data_source_id": forged_id}):
        run_id = _run_with_snapshot(exp_id, {"task": "classification", **snap})
        with sess_mod.session_factory() as db:
            with pytest.raises(HTTPException) as exc:
                _spec_data_fields_from_run(db.get(Run, run_id), db)
            assert exc.value.status_code == 400

    from pycaret_server.db import Job
    from pycaret_server.worker import _handle_run

    run_id = _run_with_snapshot(exp_id, {"task": "classification"})
    with sess_mod.session_factory() as db:
        job = Job(
            kind="run",
            run_id=run_id,
            payload={"task": "classification", "plan": "setup", "data_source_path": path},
        )
        with pytest.raises(ValueError):
            _handle_run(job, db)


# ------------------------------------------------------------- key layout


def test_new_uploads_are_keyed_under_their_workspace(client: TestClient) -> None:
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    path = ds["config"]["path"]
    assert f"/data-sources/{ws}/" in path.replace("\\", "/"), path

    from pycaret_server.datasources.uploads import upload_key

    with pytest.raises(ValueError):
        upload_key("../runs", str(uuid.uuid4()), ".csv")
    assert upload_key(ws, "f", ".csv") == f"data-sources/{ws}/f.csv"


# ------------------------------------------------- forged row, prefixed key


def test_forged_row_naming_a_foreign_upload_is_refused(client: TestClient, tmp_path: Path) -> None:
    h = _admin(client)
    ws_a = _ws(client, h)
    ws_b, hb = _other_tenant(client)
    victim = _upload_victim(client, hb, ws_b)
    path = victim["config"]["path"]

    from pycaret_server.datasources.uploads import local_file

    victim_file = local_file(path)
    assert victim_file is not None

    forged = _insert_ds(ws_a, "csv_upload", {"path": path})
    _assert_refused_everywhere(client, h, ws_a, forged, path)

    # Delete and purge from A never touch B's object.
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage.purge import collect_workspace_objects

    with sess_mod.session_factory() as db:
        assert path not in collect_workspace_objects(db, [ws_a])
    assert client.delete(f"/api/v1/data-sources/{forged}", headers=h).status_code == 204
    assert victim_file.is_file()

    # The owner is unaffected and can still read, then delete, its upload.
    r = client.get(f"/api/v1/data-sources/{victim['id']}/profile", headers=hb)
    assert r.status_code == 200, r.text
    assert client.delete(f"/api/v1/data-sources/{victim['id']}", headers=hb).status_code == 204
    assert not victim_file.exists()


# --------------------------------------------------- forged row, legacy key


def test_legacy_keys_are_accepted_only_for_the_uploading_workspace(
    client: TestClient, tmp_path: Path
) -> None:
    h = _admin(client)
    ws_a = _ws(client, h)
    ws_b, hb = _other_tenant(client)

    # B's upload from before workspace-prefixed keys: a flat object.
    legacy = tmp_path / "artifacts" / "data-sources" / f"{uuid.uuid4()}.csv"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_bytes(_VICTIM_CSV)
    path = legacy.resolve().as_uri()
    now = datetime.now(UTC)
    owner = _insert_ds(
        ws_b,
        "csv_upload",
        {"path": path, "uploaded_at": now.isoformat()},
        created_at=now - timedelta(days=2),
    )
    # A's row naming the same object, forged before the fix (later, as it must be).
    forged = _insert_ds(ws_a, "csv_upload", {"path": path}, created_at=now - timedelta(days=1))

    # The owner keeps reading its legacy upload.
    r = client.get(f"/api/v1/data-sources/{owner}/profile", headers=hb)
    assert r.status_code == 200, r.text

    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.plans import load_csv

    with sess_mod.session_factory() as db:
        assert list(load_csv(path, workspace_id=ws_b, db=db).columns) == ["salary", "ssn"]

    _assert_refused_everywhere(client, h, ws_a, forged, path)

    # A's delete leaves the object; the owner's delete removes it even though
    # the forged row still names it (a forgery does not keep an object alive).
    assert client.delete(f"/api/v1/data-sources/{forged}", headers=h).status_code == 204
    assert legacy.is_file()
    forged = _insert_ds(ws_a, "csv_upload", {"path": path})
    assert client.delete(f"/api/v1/data-sources/{owner}", headers=hb).status_code == 204
    assert not legacy.exists()


def test_legacy_key_of_the_same_workspace_still_works(client: TestClient, tmp_path: Path) -> None:
    """A single-tenant install keeps every pre-existing upload readable."""
    h = _admin(client)
    ws = _ws(client, h)
    legacy = tmp_path / "artifacts" / "data-sources" / f"{uuid.uuid4()}.csv"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_bytes(_CSV)
    for spelling in (str(legacy), legacy.resolve().as_uri()):
        ds_id = _insert_ds(ws, "csv_upload", {"path": spelling})
        r = client.get(f"/api/v1/data-sources/{ds_id}/profile", headers=h)
        assert r.status_code == 200, r.text

    # A legacy name no row names is nobody's: refused.
    from pycaret_server.datasources.base import DatasourceDriverError
    from pycaret_server.datasources.uploads import read_upload_bytes

    stray = legacy.with_name(f"{uuid.uuid4()}.csv")
    stray.write_bytes(_CSV)
    with pytest.raises(DatasourceDriverError):
        read_upload_bytes({"path": str(stray)}, workspace_id=ws)


def test_s3_keys_are_bound_to_the_workspace(client: TestClient, monkeypatch) -> None:
    from test_security_datasources import _FakeS3

    store = _FakeS3()
    import pycaret_server.storage as storage_mod
    import pycaret_server.storage.factory as factory_mod

    monkeypatch.setattr(factory_mod, "get_object_store", lambda: store)
    monkeypatch.setattr(storage_mod, "get_object_store", lambda: store)

    h = _admin(client)
    ws_a = _ws(client, h)
    ws_b, hb = _other_tenant(client)
    victim = _upload_victim(client, hb, ws_b)
    path = victim["config"]["path"]
    assert path.startswith(f"s3://pycaret-artifacts/data-sources/{ws_b}/"), path

    from pycaret_server.datasources.base import DatasourceDriverError
    from pycaret_server.datasources.uploads import read_upload_bytes

    assert read_upload_bytes(victim["config"], workspace_id=ws_b) == _VICTIM_CSV
    with pytest.raises(DatasourceDriverError):
        read_upload_bytes(victim["config"], workspace_id=ws_a)
    forged = _insert_ds(ws_a, "csv_upload", {"path": path})
    r = client.get(f"/api/v1/data-sources/{forged}/profile", headers=h)
    assert r.status_code >= 400 and "111-22-3333" not in r.text
    assert client.delete(f"/api/v1/data-sources/{forged}", headers=h).status_code == 204
    assert store.objects, "B's object must survive A's delete"


# ------------------------------------------------------- integrity report


def test_integrity_report_lists_shared_uploads_and_stray_paths(
    client: TestClient, tmp_path: Path, capsys
) -> None:
    h = _admin(client)
    ws_a = _ws(client, h)
    ws_b, hb = _other_tenant(client)

    from pycaret_server.cli import main
    from pycaret_server.datasources.upload_integrity import upload_integrity_report
    from pycaret_server.db import session as sess_mod

    _upload(client, h, ws_a, name="clean")
    with sess_mod.session_factory() as db:
        assert upload_integrity_report(db) == {"shared_uploads": [], "non_upload_paths": []}
    assert main(["check-uploads"]) == 0

    victim = _upload_victim(client, hb, ws_b)
    forged = _insert_ds(ws_a, "csv_upload", {"path": victim["config"]["path"]})
    stray = _insert_ds(ws_a, "http", {"url": "https://x.invalid", "path": "/etc/passwd"})
    with sess_mod.session_factory() as db:
        report = upload_integrity_report(db)
    (shared,) = report["shared_uploads"]
    assert set(shared["workspace_ids"]) == {ws_a, ws_b}
    assert set(shared["data_source_ids"]) == {victim["id"], forged}
    assert shared["owner_workspace_id"] == ws_b
    assert report["non_upload_paths"] == [
        {"data_source_id": stray, "workspace_id": ws_a, "kind": "http", "keys": ["path"]}
    ]
    capsys.readouterr()
    assert main(["check-uploads"]) == 1
    out = capsys.readouterr().out
    assert forged in out and stray in out
    assert "/etc/passwd" not in out  # the report names rows, never locations


def test_migrations_have_a_single_head() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    import pycaret_server

    root = Path(pycaret_server.__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "pycaret_server" / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1, f"the migrations fork: {heads}"
    # The upload-layout revision is part of that one chain.
    revisions = {r.revision for r in script.walk_revisions()}
    assert "a3522c874369" in revisions


def test_upload_layout_migration_runs_and_reports(tmp_path: Path, caplog, monkeypatch) -> None:
    """The migration only reads: it reports, on a fresh DB and on a dirty one."""
    import sqlalchemy as sa

    from pycaret_server.db.bootstrap import _run_alembic

    url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setenv("ALEMBIC_URL", url)  # env.py prefers it over the settings URL
    _run_alembic("upgrade", "a3522c874369", url=url)
    eng = sa.create_engine(url)
    now = datetime.now(UTC)
    with eng.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO users (id, email, display_name, password_hash, is_active, "
                "is_superuser, created_at, updated_at) VALUES ('u1', 'a@x.io', 'a', 'h', 1, 0, "
                ":t, :t)"
            ),
            {"t": now},
        )
        for ws in ("w1", "w2"):
            conn.execute(
                sa.text(
                    "INSERT INTO workspaces (id, name, created_by, created_at, updated_at) "
                    "VALUES (:id, :id, 'u1', :t, :t)"
                ),
                {"id": ws, "t": now},
            )
        name = f"{uuid.uuid4()}.csv"
        for i, ws in enumerate(("w1", "w2")):
            conn.execute(
                sa.text(
                    "INSERT INTO data_sources (id, workspace_id, name, kind, config, created_by, "
                    "created_at, updated_at) VALUES (:id, :ws, :id, 'csv_upload', :cfg, 'u1', "
                    ":t, :t)"
                ),
                {
                    "id": f"ds{i}",
                    "ws": ws,
                    "cfg": f'{{"path": "s3://b/data-sources/{name}"}}',
                    "t": now + timedelta(seconds=i),
                },
            )
    eng.dispose()
    with caplog.at_level(logging.WARNING):
        _run_alembic("upgrade", "head", url=url)
    assert "ds1" in caplog.text and "w2" in caplog.text
    eng = sa.create_engine(url)
    with eng.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM data_sources")).scalar() == 2
    eng.dispose()


# -------------------------------------------------------- URL redaction


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://user:hunter2@api.example.com/x", "https://user:********@api.example.com/x"),
        ("https://ghp_abc123@github.com/o/r.git", "https://********@github.com/o/r.git"),
        (
            "https://h/x?token=t0k&page=2&api_key=k3y&sig=s1g&key=k&X-Amz-Signature=abc",
            "https://h/x?token=********&page=2&api_key=********&sig=********&key=********"
            "&X-Amz-Signature=********",
        ),
        ("postgresql://svc:p%40ss@db:5432/app", "postgresql://svc:********@db:5432/app"),
        ("https://h/cb#access_token=abc&state=1", "https://h/cb#access_token=********&state=1"),
        ("https://api.example.com/v1/items?page=3", "https://api.example.com/v1/items?page=3"),
        ("not a url", "not a url"),
    ],
)
def test_redact_url_masks_userinfo_and_token_params(raw: str, expected: str) -> None:
    from pycaret_server.datasources.redaction import redact_url

    assert redact_url(raw) == expected


def test_url_credentials_are_redacted_in_responses_logs_and_audit(
    client: TestClient, caplog
) -> None:
    from pycaret_server.datasources.redaction import redact_config, redact_urls_in_text

    cfg = {
        "url": "https://bob:pw@api.example.com/v1?access_token=SEKRET&page=1",
        "dsn": "postgres://svc:SEKRET@db/app",
        "auth": {"password": "SEKRET", "user": "bob"},
        "nested": [{"base_url": "https://x/?sig=SEKRET"}],
        "table": "events",
    }
    out = redact_config(cfg)
    assert "SEKRET" not in repr(out)
    assert out["table"] == "events" and out["auth"]["user"] == "bob"
    assert out["url"] == "https://bob:********@api.example.com/v1?access_token=********&page=1"
    assert (
        redact_urls_in_text("GET https://h/x?key=SEKRET failed: 401")
        == "GET https://h/x?key=******** failed: 401"
    )

    # API responses: an HTTP data source registered with a credentialed URL.
    h = _admin(client)
    ws = _ws(client, h)
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources",
        headers=h,
        json={"name": "api", "kind": "http", "config": {"url": cfg["url"]}},
    )
    assert r.status_code == 201, r.text
    assert "SEKRET" not in r.text
    listed = client.get(f"/api/v1/workspaces/{ws}/data-sources", headers=h)
    assert "SEKRET" not in listed.text

    # Audit entries: the request body is stored scrubbed.
    from sqlalchemy import select

    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        payloads = db.scalars(select(AuditLog.payload)).all()
    assert payloads and "SEKRET" not in repr(payloads)

    # Logs: a driver failure carrying the URL is logged redacted.
    from pycaret_server.api.connections import safe_driver_error

    with caplog.at_level(logging.WARNING):
        safe_driver_error(
            RuntimeError("Client error '401' for url 'https://h/x?token=SEKRET'"), "connect"
        )
    assert "SEKRET" not in caplog.text and "token=********" in caplog.text
