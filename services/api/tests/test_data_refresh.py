"""Data refresh: snapshots, history, schema changes, schedule settings and follow-ups.

The "database" is a SQLite file read through a fake driver registered under the
``postgres`` kind (pg / pymysql / pyodbc are not in the test image); the engine, the
API, the scheduler handler and the storage are the real ones.
"""

from __future__ import annotations

import base64
import json
import socket
from collections.abc import Generator
from pathlib import Path

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from pycaret_server import data_refresh as dr
from pycaret_server.datasources import url_fetch
from pycaret_server.security import egress

PUBLIC = "93.184.216.34"
CSV1 = b"a,b,c\n1,x,0.5\n2,y,1.5\n3,z,2.5\n"
CSV2 = b"a,b,c\n1,x,0.5\n2,y,1.5\n3,z,2.5\n4,w,3.5\n"
CSV_NO_C = b"a,b\n1,x\n2,y\n3,z\n"


# ----------------------------------------------------------------- fixtures


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.delenv("PYCARET_ALLOW_PRIVATE_EGRESS", raising=False)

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


@pytest.fixture(autouse=True)
def dns(monkeypatch):
    def fake(host, port=0, *a, **k):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC, port))]

    monkeypatch.setattr(egress, "_getaddrinfo", fake)


@pytest.fixture
def env(client):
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
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    me = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    return client, headers, ws, me


def _session():
    from pycaret_server.db import get_session

    return get_session()


class SqliteDriver:
    """Reads ``orders`` from a SQLite file like a database driver would."""

    kind = "postgres"

    def __init__(self, path: Path, *, fail: Exception | None = None) -> None:
        self.path = path
        self.fail = fail
        self.reads = 0

    def read_full(self, *, config, secret_value):
        self.reads += 1
        if self.fail is not None:
            raise self.fail
        eng = create_engine(f"sqlite:///{self.path}")
        try:
            return pd.read_sql("SELECT * FROM orders", eng)
        finally:
            eng.dispose()


@pytest.fixture
def database(tmp_path, monkeypatch):
    path = tmp_path / "shop.sqlite"
    drv = SqliteDriver(path)

    def write(df: pd.DataFrame) -> None:
        eng = create_engine(f"sqlite:///{path}")
        df.to_sql("orders", eng, index=False, if_exists="replace")
        eng.dispose()

    write(pd.DataFrame({"id": [1, 2, 3], "amount": [10.5, 20.0, 7.25], "city": ["a", "b", "c"]}))
    import pycaret_server.datasources as ds_pkg

    monkeypatch.setattr(ds_pkg, "get_driver", lambda kind: drv)
    drv.write = write  # type: ignore[attr-defined]
    return drv


def make_source(env, name="orders", kind="postgres", config=None) -> str:
    from pycaret_server.db import DataSource

    _client, _h, ws, me = env
    with _session() as s:
        ds = DataSource(
            workspace_id=ws, name=name, kind=kind, config=config or {"table": "orders"}, created_by=me
        )
        s.add(ds)
        s.commit()
        return ds.id


def refresh(ds_id, me, **kw):
    with _session() as s:
        return dr.refresh_data_source(s, ds_id, user_id=me, **kw), s


def versions(ds_id):
    from pycaret_server.db import Dataset

    with _session() as s:
        return list(
            s.scalars(
                select(Dataset).where(Dataset.data_source_id == ds_id).order_by(Dataset.version)
            )
        )


# ----------------------------------------------------------------- schema diff


def cols(**types):
    return [{"name": n, "dtype": t} for n, t in types.items()]


def test_diff_added_removed_renamed_and_type_changes():
    old = cols(id="int64", amount="float64", city="object")
    assert dr.diff_schemas(old, old) == []
    # int -> float (a NULL appeared) is not a type change
    assert dr.diff_schemas(cols(a="int64"), cols(a="float64")) == []
    kinds = {
        (c["kind"], c["column"]) for c in dr.diff_schemas(old, cols(**{**dict(old_t(old)), "x": "int64"}))
    }
    assert kinds == {("added", "x")}
    changes = dr.diff_schemas(old, cols(id="int64", amount="object", city="object"))
    assert changes == [{"kind": "type_changed", "column": "amount", "from": "number", "to": "text"}]
    changes = dr.diff_schemas(old, cols(id="int64", amount="float64"))
    assert changes == [{"kind": "removed", "column": "city"}]
    # same type + similar name: a rename, not remove + add
    changes = dr.diff_schemas(old, cols(id="int64", amount="float64", town="object"))
    assert changes == [{"kind": "renamed", "column": "city", "to_column": "town"}]
    changes = dr.diff_schemas(
        cols(customer_name="object", x="int64"), cols(customer_names="object", x="int64")
    )
    assert changes[0]["kind"] == "renamed"
    assert dr.is_breaking([{"kind": "added", "column": "z"}]) is False
    assert dr.is_breaking([{"kind": "removed", "column": "z"}]) is True
    assert dr.diff_schemas(None, old) == []


def old_t(columns):
    return {c["name"]: c["dtype"] for c in columns}


def test_coarse_types():
    assert dr.coarse_type("int64") == dr.coarse_type("float64") == "number"
    assert dr.coarse_type("bool") == "boolean"
    assert dr.coarse_type("datetime64[ns]") == "date"
    assert dr.coarse_type("object") == "text"


# ----------------------------------------------------------------- share links


def test_provider_links_are_turned_into_download_links():
    n = url_fetch.normalise_url
    assert n("https://www.dropbox.com/s/abc/file.xlsx?dl=0") == (
        "https://www.dropbox.com/s/abc/file.xlsx?dl=1"
    )
    assert "rlkey=k" in n("https://www.dropbox.com/scl/fi/xyz/f.csv?rlkey=k&dl=0")
    sp = n("https://contoso-my.sharepoint.com/:x:/g/personal/a_b/EAbc?e=xyz")
    assert sp.endswith("download=1") and "e=xyz" in sp
    raw = "https://1drv.ms/x/s!AbCdEf"
    od = n(raw)
    token = od.split("/shares/u!")[1].split("/root/content")[0]
    assert base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode() == raw
    assert n("https://drive.google.com/file/d/FILEID/view?usp=sharing") == (
        "https://drive.google.com/uc?export=download&id=FILEID"
    )
    assert n("https://docs.google.com/spreadsheets/d/SHEET/edit?gid=5#gid=5") == (
        "https://docs.google.com/spreadsheets/d/SHEET/export?format=csv&gid=5"
    )
    for link in (
        "https://www.dropbox.com/s/abc/file.xlsx?dl=0",
        "https://contoso-my.sharepoint.com/:x:/g/personal/a_b/EAbc?e=xyz",
        "https://1drv.ms/x/s!AbCdEf",
        "https://drive.google.com/file/d/FILEID/view",
    ):
        assert n(n(link)) == n(link)  # what is stored can be normalised again
    assert n("https://example.com/data.csv") == "https://example.com/data.csv"


@pytest.mark.parametrize(
    "link",
    [
        "https://app.box.com/s/abc",
        "https://www.icloud.com/numbers/abc",
        "https://www.notion.so/page",
        "https://www.dropbox.com/scl/fo/folder/x?rlkey=k",
    ],
)
def test_unsupported_providers_say_so(link):
    with pytest.raises(url_fetch.UrlImportError) as ei:
        url_fetch.normalise_url(link)
    assert ei.value.code == "url_provider_unsupported"


def serve(monkeypatch, handler):
    monkeypatch.setattr(
        url_fetch,
        "_make_client",
        lambda timeout: httpx.Client(
            transport=httpx.MockTransport(handler), timeout=timeout, follow_redirects=False
        ),
    )


def resp(body: bytes, ctype="text/csv", status=200):
    def make(_req):
        content = iter([body]) if body else iter(())
        return httpx.Response(
            status, headers={"content-type": ctype, "content-length": str(len(body))}, content=content
        )

    return make


def from_url(env, url="https://data.example.com/orders.csv", **body):
    client, headers, ws, _me = env
    return client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-url",
        json={"url": url, **body},
        headers=headers,
    )


def test_a_sheet_that_needs_a_sign_in_gets_a_clear_error(env, monkeypatch):
    serve(monkeypatch, resp(b"<!doctype html><html><body>Sign in</body></html>", "text/html"))
    r = from_url(env, "https://docs.google.com/spreadsheets/d/SHEET/edit?gid=0")
    assert r.status_code == 422 and r.json()["code"] == "url_login_required"
    r = from_url(env, "https://app.box.com/s/abc")
    assert r.status_code == 422 and r.json()["code"] == "url_provider_unsupported"
    # a plain page on an ordinary site keeps the old message
    r = from_url(env, "https://example.com/page")
    assert r.json()["code"] == "url_not_data"


# ----------------------------------------------------------------- connect errors + ssl


def test_new_connect_failure_codes():
    from pycaret_server.datasources import connect_errors as ce
    from pycaret_server.security.egress import EgressBlockedError

    assert ce.classify_connect_error(EgressBlockedError("no")).code == ce.HOST_BLOCKED
    assert ce.classify_connect_error(ModuleNotFoundError("No module named 'pymysql'")).code == (
        ce.DRIVER_UNAVAILABLE
    )
    assert ce.classify_text("connection to server failed: SSL error: certificate verify failed") == (
        ce.SSL_FAILED
    )
    assert ce.classify_text('FATAL: no pg_hba.conf entry for host, user, database, no encryption') == (
        ce.SSL_FAILED
    )
    assert ce.classify_text("password authentication failed for user x") == ce.AUTH_FAILED
    assert set(ce.MESSAGES) >= {ce.SSL_FAILED, ce.HOST_BLOCKED, ce.DRIVER_UNAVAILABLE}
    # a user called "ssl" does not steer the text fallback
    assert ce.classify_text("connection refused for user ssl", ["ssl"]) == ce.HOST_UNREACHABLE


def test_ssl_modes_reach_the_connection_url():
    from pycaret_server.datasources import mssql_driver, mysql_driver, postgres_driver
    from pycaret_server.datasources.sql_guard import InvalidNameError

    base = {"host": "db.example.com", "database": "d", "user": "u"}
    assert postgres_driver._build_url(base, "pw").query == {}
    assert postgres_driver._build_url({**base, "ssl_mode": "require"}, "pw").query == {
        "sslmode": "require"
    }
    q = postgres_driver._build_url({**base, "ssl_mode": "verify"}, "pw").query
    assert q["sslmode"] == "verify-full" and q["sslrootcert"] == "system"
    assert mysql_driver._build_url({**base, "ssl_mode": "require"}, "pw").query == {
        "ssl_check_hostname": "false"
    }
    verify = mysql_driver._build_url({**base, "ssl_mode": "verify"}, "pw").query
    assert verify["ssl_check_hostname"] == "false"
    ms = mssql_driver._build_url({**base, "ssl_mode": "verify"}, "pw").query
    assert ms["Encrypt"] == "yes" and ms["TrustServerCertificate"] == "no"
    ms = mssql_driver._build_url({**base, "ssl_mode": "require"}, "pw").query
    assert ms["Encrypt"] == "yes" and ms["TrustServerCertificate"] == "yes"
    with pytest.raises(InvalidNameError):
        postgres_driver._build_url({**base, "ssl_mode": "nope"}, "pw")
    # the password never lands in the query
    assert "pw" not in json.dumps(dict(postgres_driver._build_url(base, "pw").query))


def test_kinds_report_whether_the_driver_is_installed(client):
    from pycaret_server.datasources import factory

    body = client.get("/api/v1/datasource-kinds").json()
    by = {row["kind"]: row for row in body["catalogue"]}
    assert all("available" in row for row in by.values())
    assert by["csv_upload"]["available"] is True and by["http"]["available"] is True
    ok, package = factory.availability("not-a-real-kind")
    assert ok is True and package is None


def test_unavailable_driver_is_reported_with_its_package(monkeypatch):
    from pycaret_server.datasources import factory

    monkeypatch.setitem(factory._REQUIRES, "mysql", ("module_that_is_not_there_xyz", "pymysql"))
    assert factory.availability("mysql") == (False, "pymysql")
    row = next(r for r in factory.catalogue() if r["kind"] == "mysql")
    assert row["available"] is False and row["missing_package"] == "pymysql"


# ----------------------------------------------------------------- snapshots (database)


def test_first_refresh_copies_the_table_and_runs_can_train_on_it(env, database):
    _c, _h, _ws, me = env
    ds_id = make_source(env)
    result, s = refresh(ds_id, me, trigger="manual")
    assert result.status == "updated" and result.first and result.rows == 3
    v = versions(ds_id)
    assert [d.version for d in v] == [1] and v[0].content_hash and v[0].snapshot_uri
    assert v[0].status == "active" and v[0].trigger == "manual"
    assert [c["name"] for c in v[0].schema_json["columns"]] == ["id", "amount", "city"]
    from pycaret_server.datasources.uploads import local_file

    saved = local_file(v[0].snapshot_uri)
    assert saved is not None and len(pd.read_csv(saved)) == 3
    # a run reads the active snapshot (what dispatch_run now resolves)
    from pycaret_server.db import DataSource

    with _session() as s2:
        ds = s2.get(DataSource, ds_id)
        assert dr.active_snapshot_path(s2, ds) == v[0].snapshot_uri
        assert ds.last_refresh_status == "ok" and ds.last_refresh_at is not None


def test_a_database_source_gets_its_first_copy_when_a_run_needs_it(env, database):
    from pycaret_server.db import DataSource

    ds_id = make_source(env)
    with _session() as s:
        ds = s.get(DataSource, ds_id)
        path = dr.active_snapshot_path(s, ds)
    assert path and database.reads == 1 and len(versions(ds_id)) == 1
    assert versions(ds_id)[0].trigger == "first_use"


def test_unchanged_data_creates_no_new_version(env, database):
    _c, _h, _ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    result, _s = refresh(ds_id, me)
    assert result.status == "unchanged" and not result.changed
    assert len(versions(ds_id)) == 1
    from pycaret_server.db import DataSource

    with _session() as s:
        assert s.get(DataSource, ds_id).last_checked_at is not None


def test_row_order_does_not_count_as_a_change(env, database):
    _c, _h, _ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    database.write(
        pd.DataFrame({"id": [3, 1, 2], "amount": [7.25, 10.5, 20.0], "city": ["c", "a", "b"]})
    )
    result, _s = refresh(ds_id, me)
    assert result.status == "unchanged"
    database.write(
        pd.DataFrame({"id": [3, 1, 2], "amount": [7.25, 10.5, 99.0], "city": ["c", "a", "b"]})
    )
    result, _s = refresh(ds_id, me)
    assert result.status == "updated" and len(versions(ds_id)) == 2


def test_added_columns_are_listed_and_not_breaking(env, database):
    _c, _h, _ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    database.write(
        pd.DataFrame(
            {"id": [1, 2, 3], "amount": [10.5, 20.0, 7.25], "city": ["a", "b", "c"], "vip": [0, 1, 0]}
        )
    )
    result, _s = refresh(ds_id, me, trigger="schedule", schema_policy="pause")
    assert result.status == "updated" and not result.breaking
    assert result.schema_changes == [{"kind": "added", "column": "vip"}]
    assert versions(ds_id)[-1].schema_changes == [{"kind": "added", "column": "vip"}]


def test_a_scheduled_breaking_change_is_held_until_accepted(env, database):
    _c, _h, _ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    database.write(pd.DataFrame({"id": [1, 2, 3], "amount": [10.5, 20.0, 7.25]}))  # city is gone
    result, _s = refresh(ds_id, me, trigger="schedule", schema_policy="pause")
    assert result.status == "held" and result.breaking and result.held
    assert result.schema_changes == [{"kind": "removed", "column": "city"}]
    v = versions(ds_id)
    assert [d.status for d in v] == ["active", "held"]
    from pycaret_server.db import DataSource

    with _session() as s:
        ds = s.get(DataSource, ds_id)
        assert dr.active_snapshot(s, ds).version == 1  # runs still read the old columns
        assert dr.active_snapshot_path(s, ds) == v[0].snapshot_uri
        held = s.get(type(v[1]), v[1].id)
        dr.accept_snapshot(s, ds, held)
        assert dr.active_snapshot(s, ds).version == 2


def test_a_person_pressing_refresh_accepts_changed_columns(env, database):
    _c, _h, _ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    database.write(pd.DataFrame({"id": [1, 2, 3], "amount": [10.5, 20.0, 7.25]}))
    result, _s = refresh(ds_id, me, trigger="manual")
    assert result.status == "updated" and result.breaking
    assert [d.status for d in versions(ds_id)] == ["active", "active"]


def test_old_snapshot_files_beyond_keep_are_deleted_but_rows_stay(env, database):
    _c, _h, _ws, me = env
    ds_id = make_source(env)
    from pycaret_server.datasources.uploads import local_file

    for i in range(4):
        database.write(pd.DataFrame({"id": [1, 2, 3], "amount": [1.0, 2.0, 3.0 + i]}))
        refresh(ds_id, me, keep=2)
    v = versions(ds_id)
    assert [d.version for d in v] == [1, 2, 3, 4]
    assert [bool(d.snapshot_uri) for d in v] == [False, False, True, True]
    assert all(local_file(d.snapshot_uri).exists() for d in v[2:])


def test_failures_are_coded_recorded_and_announced_once(env, database, monkeypatch):
    _c, _h, _ws, me = env
    ds_id = make_source(env)
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        dr, "notify_event", lambda db, ds, event, extra, uid: sent.append((event, extra)) or {}
    )
    database.fail = RuntimeError('password authentication failed for user "svc" at 10.1.2.3')
    for _ in range(2):
        with pytest.raises(dr.RefreshFailed) as ei:
            refresh(ds_id, me, trigger="schedule", notify=True, notify_user_id=me)
    assert ei.value.code == "auth_failed"
    assert "10.1.2.3" not in ei.value.message and "svc" not in ei.value.message
    from pycaret_server.db import DataSource

    with _session() as s:
        ds = s.get(DataSource, ds_id)
        assert ds.last_refresh_status == "error" and ds.last_refresh_error == "auth_failed"
        assert ds.refresh_failures == 2
    assert sent == [("refresh_failed", {"code": "auth_failed"})]  # one notice, not one per try
    database.fail = None
    result, _s = refresh(ds_id, me)
    assert result.status == "updated"
    with _session() as s:
        assert s.get(DataSource, ds_id).refresh_failures == 0


def test_a_missing_driver_library_is_a_coded_failure(env, database):
    _c, _h, _ws, me = env
    ds_id = make_source(env)
    database.fail = ModuleNotFoundError("No module named 'pymysql'")
    with pytest.raises(dr.RefreshFailed) as ei:
        refresh(ds_id, me)
    assert ei.value.code == "driver_unavailable"


def test_the_plan_row_limit_applies_to_every_snapshot(env, database, monkeypatch):
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_ONVO_SECRET_KEY", "onvo_test_secret_key_x")
    monkeypatch.setenv("PYCARET_ONVO_PUBLISHABLE_KEY", "onvo_test_publishable_key_x")
    monkeypatch.setenv("PYCARET_ONVO_PRICE_ID_PRO", "cmpricepro0001")
    monkeypatch.setenv("PYCARET_PLAN_LIMITS", json.dumps({"free": {"max_dataset_rows": 2}}))
    get_settings.cache_clear()
    _c, _h, _ws, me = env
    ds_id = make_source(env)
    with pytest.raises(dr.RefreshFailed) as ei:
        refresh(ds_id, me)
    assert ei.value.code == "dataset_rows_limit"
    assert versions(ds_id) == []


# ----------------------------------------------------------------- follow-ups


def test_follow_ups_run_only_for_changed_and_accepted_data(env, database, monkeypatch):
    _c, _h, _ws, me = env
    ds_id = make_source(env)
    calls: list[tuple] = []
    monkeypatch.setattr(
        dr, "_start_guarded_retrain", lambda db, ds, i: calls.append(("retrain", i)) or {"id": i}
    )
    monkeypatch.setattr(
        dr, "_rerun_pipeline", lambda db, ds, i, u: calls.append(("rerun", i)) or {"id": i}
    )
    monkeypatch.setattr(dr, "_drift_check", lambda db, i, u: calls.append(("drift", i)) or {"id": i})
    monkeypatch.setattr(dr, "linked_deployments", lambda db, ds: [{"id": "dep-1"}])
    monkeypatch.setattr(dr, "notify_event", lambda *a, **k: calls.append(("notify", a[2])) or {})
    spec = {
        "on_change": {
            "retrain_deployment_ids": ["dep-1"],
            "rerun_pipeline_ids": ["spec-1"],
            "drift_check": True,
        }
    }
    from pycaret_server.db import DataSource

    def go(trigger="schedule"):
        result, _s = refresh(ds_id, me, trigger=trigger, schema_policy="pause")
        with _session() as s:
            return result, dr.run_after_refresh(s, s.get(DataSource, ds_id), result, spec, me)

    go()  # first copy: changed -> follow-ups run
    assert calls == [("retrain", "dep-1"), ("rerun", "spec-1"), ("drift", "dep-1")]
    calls.clear()
    go()  # unchanged -> nothing
    assert calls == []
    database.write(pd.DataFrame({"id": [1, 2, 3], "amount": [10.5, 20.0, 7.25]}))  # held
    result, out = go()
    assert result.held and ("retrain", "dep-1") not in calls and out["retrain"] == []
    assert calls == [("notify", "held")]


def test_retraining_ignores_a_held_version(env, database):
    from pycaret_server.db import Dataset, PipelineSpec
    from pycaret_server.retraining import resolve_latest_dataset

    _c, _h, _ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    database.write(pd.DataFrame({"id": [1, 2, 3], "amount": [10.5, 20.0, 7.25]}))
    refresh(ds_id, me, trigger="schedule", schema_policy="pause")
    v1 = versions(ds_id)[0]
    with _session() as s:
        spec = PipelineSpec(
            experiment_id="x", dataset_id=v1.id, name="p", family_id="f", created_by=me
        )
        latest = resolve_latest_dataset(s, spec)
        assert latest is not None and latest.version == 1 and s.get(Dataset, latest.id).status == "active"


# ----------------------------------------------------------------- links (re-fetch)


def test_a_link_source_keeps_its_link_secret_and_can_be_refetched(env, monkeypatch):
    client, headers, _ws, me = env
    body = {"v": CSV1}
    serve(monkeypatch, lambda req: resp(body["v"])(req))
    r = from_url(env, "https://data.example.com/orders.csv?token=SECRET123", name="orders")
    assert r.status_code == 201, r.text
    ds = r.json()
    assert "SECRET123" not in r.text and ds["config"]["refresh_url_secret"] == "********"
    got = client.get(f"/api/v1/data-sources/{ds['id']}", headers=headers)
    assert "SECRET123" not in got.text
    ok, _reason = dr.refreshable(type("D", (), {"kind": "csv_upload", "config": {"refresh_url_secret": "x"}})())
    assert ok

    first = client.post(f"/api/v1/data-sources/{ds['id']}/refresh", headers=headers)
    assert first.status_code == 201, first.text
    # the file the link gave when it was added is version 1; the same data is nothing new
    assert first.json()["refresh"]["status"] == "unchanged" and first.json()["version"] == 1
    again = client.post(f"/api/v1/data-sources/{ds['id']}/refresh", headers=headers)
    assert again.json()["refresh"]["status"] == "unchanged" and again.json()["version"] == 1
    body["v"] = CSV2
    third = client.post(f"/api/v1/data-sources/{ds['id']}/refresh", headers=headers).json()
    assert third["version"] == 2 and third["row_count"] == 4
    assert third["refresh"]["previous_rows"] == 3

    from pycaret_server.db import DataSource

    with _session() as s:
        cfg = s.get(DataSource, ds["id"]).config
        assert cfg["rows"] == 4 and cfg["path"] == third["snapshot_uri"]  # runs read the new file
    prof = client.get(f"/api/v1/data-sources/{ds['id']}/profile", headers=headers).json()
    assert prof["shape"]["rows"] == 4


def test_a_plain_upload_registers_its_file_as_version_one(env):
    client, headers, ws, _me = env
    up = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/upload",
        headers=headers,
        files={"file": ("a.csv", CSV1, "text/csv")},
        data={"name": "plain"},
    ).json()
    r = client.post(f"/api/v1/data-sources/{up['id']}/refresh", headers=headers)
    assert r.status_code == 201 and r.json()["version"] == 1
    again = client.post(f"/api/v1/data-sources/{up['id']}/refresh", headers=headers).json()
    assert again["refresh"]["status"] == "unchanged"
    state = client.get(f"/api/v1/data-sources/{up['id']}/auto-refresh", headers=headers).json()
    assert state["refreshable"] is False and state["reason"] == "upload_not_refreshable"
    put = client.put(
        f"/api/v1/data-sources/{up['id']}/auto-refresh",
        headers=headers,
        json={"frequency": "daily"},
    )
    assert put.status_code == 400 and put.json()["code"] == "data_source_not_refreshable"


# ----------------------------------------------------------------- auto-refresh API


def test_auto_refresh_settings_schedule_history_and_hold_flow(env, monkeypatch):
    client, headers, _ws, _me = env
    body = {"v": CSV1}
    serve(monkeypatch, lambda req: resp(body["v"])(req))
    ds = from_url(env, name="orders").json()
    url = f"/api/v1/data-sources/{ds['id']}/auto-refresh"

    state = client.get(url, headers=headers).json()
    assert state["refreshable"] and state["schedule"] is None and state["history"] == []

    put = client.put(url, headers=headers, json={"frequency": "daily", "hour": 5, "keep": 3})
    assert put.status_code == 200, put.text
    sched = put.json()["schedule"]
    assert sched["enabled"] and sched["frequency"] == "daily" and sched["hour"] == 5
    assert sched["next_run_at"] and sched["schedule"]["cron"].split()[1] == "5"
    assert put.json()["settings"]["keep"] == 3 and put.json()["settings"]["schema_policy"] == "pause"
    # the plain /schedules API shows the same single job and refuses a second one
    items = client.get(f"/api/v1/workspaces/{_ws}/schedules", headers=headers).json()["items"]
    assert [i["kind"] for i in items] == ["dataset_refresh"]
    dup = client.post(
        f"/api/v1/workspaces/{_ws}/schedules",
        headers=headers,
        json={
            "kind": "dataset_refresh",
            "target_id": ds["id"],
            "schedule": {"interval_seconds": 3600},
        },
    )
    assert dup.status_code == 409 and dup.json()["code"] == "data_source_already_has_a_refresh_schedule"

    # tick 1 (run-now): first copy
    sid = sched["id"]
    ran = client.post(f"/api/v1/schedules/{sid}/run-now", headers=headers)
    assert ran.status_code == 200 and ran.json()["last_status"] == "ok"
    state = client.get(url, headers=headers).json()
    assert [h["version"] for h in state["history"]] == [1] and state["last_refreshed_at"]
    # tick 2: nothing changed -> no version
    client.post(f"/api/v1/schedules/{sid}/run-now", headers=headers)
    assert len(client.get(url, headers=headers).json()["history"]) == 1
    # tick 3: a column disappeared -> held, active data untouched
    body["v"] = CSV_NO_C
    client.post(f"/api/v1/schedules/{sid}/run-now", headers=headers)
    state = client.get(url, headers=headers).json()
    assert [h["status"] for h in state["history"]] == ["held", "active"]
    held = state["held"]
    assert held["schema_changes"] == [{"kind": "removed", "column": "c"}]
    from pycaret_server.db import DataSource

    with _session() as s:
        assert s.get(DataSource, ds["id"]).config["columns"] == ["a", "b", "c"]
    # accept it
    acc = client.post(
        f"/api/v1/data-sources/{ds['id']}/datasets/{held['id']}/accept", headers=headers
    )
    assert acc.status_code == 200 and acc.json()["held"] is None
    with _session() as s:
        assert s.get(DataSource, ds["id"]).config["columns"] == ["a", "b"]
    missing = client.post(
        f"/api/v1/data-sources/{ds['id']}/datasets/nope/accept", headers=headers
    )
    assert missing.status_code == 404 and missing.json()["code"] == "dataset_version_not_found"

    # off: the schedule stays (settings kept) but is disabled
    off = client.put(url, headers=headers, json={"frequency": "off"}).json()
    assert off["schedule"]["enabled"] is False and off["schedule"]["next_run_at"] is None


def test_hourly_and_weekly_schedules_and_validation(env, monkeypatch):
    client, headers, _ws, _me = env
    serve(monkeypatch, resp(CSV1))
    ds = from_url(env, name="orders").json()
    url = f"/api/v1/data-sources/{ds['id']}/auto-refresh"
    hourly = client.put(url, headers=headers, json={"frequency": "hourly"}).json()
    assert hourly["schedule"]["schedule"]["cron"].endswith(" * * * *")
    weekly = client.put(
        url, headers=headers, json={"frequency": "weekly", "weekday": 2, "hour": 4}
    ).json()
    assert weekly["schedule"]["schedule"]["cron"].endswith(" 4 * * wed")
    assert client.put(url, headers=headers, json={"frequency": "yearly"}).status_code in (400, 422)
    bad = client.put(
        url,
        headers=headers,
        json={"frequency": "daily", "on_change": {"retrain_deployment_ids": ["nope"]}},
    )
    assert bad.status_code == 400 and bad.json()["code"] == "refresh_deployment_not_found"
    bad = client.put(
        url,
        headers=headers,
        json={"frequency": "daily", "on_change": {"rerun_pipeline_ids": ["nope"]}},
    )
    assert bad.json()["code"] == "refresh_pipeline_not_linked"
    api_bad = client.post(
        f"/api/v1/workspaces/{_ws}/schedules",
        headers=headers,
        json={
            "kind": "dataset_refresh",
            "target_id": ds["id"],
            "schedule": {"interval_seconds": 3600},
            "spec": {"keep": 99},
        },
    )
    assert api_bad.status_code in (400, 409)


def test_plan_minimum_interval_applies_to_auto_refresh(env, monkeypatch):
    from pycaret_server.config import get_settings

    client, headers, _ws, _me = env
    serve(monkeypatch, resp(CSV1))
    ds = from_url(env, name="orders").json()
    monkeypatch.setenv("PYCARET_ONVO_SECRET_KEY", "onvo_test_secret_key_x")
    monkeypatch.setenv("PYCARET_ONVO_PUBLISHABLE_KEY", "onvo_test_publishable_key_x")
    monkeypatch.setenv("PYCARET_ONVO_PRICE_ID_PRO", "cmpricepro0001")
    monkeypatch.setenv("PYCARET_PLAN_LIMITS", json.dumps({"free": {"min_schedule_seconds": 86400}}))
    get_settings.cache_clear()
    r = client.put(
        f"/api/v1/data-sources/{ds['id']}/auto-refresh", headers=headers, json={"frequency": "hourly"}
    )
    assert r.status_code == 402 and r.json()["code"] == "schedule_too_frequent"


def test_viewers_read_but_only_admins_schedule(env, monkeypatch):
    from _project_world import add_user

    client, headers, ws, _me = env
    serve(monkeypatch, resp(CSV1))
    ds = from_url(env, name="orders").json()
    _uid, vh = add_user(ws, "viewer@example.com", "viewer")
    _uid, mh = add_user(ws, "member@example.com", "member")
    url = f"/api/v1/data-sources/{ds['id']}/auto-refresh"
    assert client.get(url, headers=vh).status_code == 200
    assert client.put(url, headers=vh, json={"frequency": "daily"}).status_code == 403
    assert client.put(url, headers=mh, json={"frequency": "daily"}).status_code == 403
    assert client.post(f"/api/v1/data-sources/{ds['id']}/refresh", headers=vh).status_code == 403
    assert client.post(f"/api/v1/data-sources/{ds['id']}/refresh", headers=mh).status_code == 201
    # a viewer sees the state, not which pipelines and deployments are linked
    assert client.get(url, headers=vh).json()["linked"] == {"pipelines": [], "deployments": []}


def test_linked_pipelines_and_deployments(env, database):
    from pycaret_server.db import (
        Dataset,
        DataSource,
        Deployment,
        Experiment,
        Pipeline,
        PipelineSpec,
        Project,
    )

    _c, _h, ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    snap = versions(ds_id)[0]
    with _session() as s:
        proj = Project(workspace_id=ws, name="p", created_by=me)
        s.add(proj)
        s.flush()
        exp = Experiment(project_id=proj.id, name="e", task="classification", created_by=me)
        s.add(exp)
        s.flush()
        spec = PipelineSpec(
            experiment_id=exp.id, dataset_id=snap.id, name="churn", family_id="fam-1", created_by=me
        )
        s.add(spec)
        s.flush()
        pipe = Pipeline(
            workspace_id=ws,
            name="m",
            stored_path="x",
            created_by=me,
            pipeline_spec_id=spec.id,
        )
        s.add(pipe)
        s.flush()
        s.add(
            Deployment(
                workspace_id=ws, pipeline_id=pipe.id, endpoint_slug="churn-1", created_by=me
            )
        )
        s.commit()
        ds = s.get(DataSource, ds_id)
        pipes = dr.linked_pipelines(s, ds)
        deps = dr.linked_deployments(s, ds)
        assert [p["name"] for p in pipes] == ["churn"]
        assert [(d["slug"], d["has_retrain_schedule"]) for d in deps] == [("churn-1", False)]
        assert s.get(Dataset, snap.id) is not None
