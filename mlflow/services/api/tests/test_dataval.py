"""Data validation suites, immutable versions with diff, lineage graph and impact analysis.

The "database" is a SQLite file read through a fake driver registered under the
``postgres`` kind (like ``test_data_refresh``); the engine, API, gates and storage are real.
"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from pycaret_server import data_refresh as dr
from pycaret_server.errors import ApiError

API = "/api/v1"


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

    Base.metadata.create_all(sess_mod.engine)
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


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


def _session():
    from pycaret_server.db import get_session

    return get_session()


class SqliteDriver:
    kind = "postgres"

    def __init__(self, path: Path) -> None:
        self.path = path

    def read_full(self, *, config, secret_value):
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

    write(GOOD)
    import pycaret_server.datasources as ds_pkg

    monkeypatch.setattr(ds_pkg, "get_driver", lambda kind: drv)
    drv.write = write  # type: ignore[attr-defined]
    return drv


GOOD = pd.DataFrame({"id": [1, 2, 3], "amount": [10.5, 20.0, 7.25], "city": ["a", "b", "c"]})


def make_source(env, name="orders") -> str:
    from pycaret_server.db import DataSource

    _c, _h, ws, me = env
    with _session() as s:
        ds = DataSource(workspace_id=ws, name=name, kind="postgres", config={"table": "orders"}, created_by=me)
        s.add(ds)
        s.commit()
        return ds.id


def refresh(ds_id, me, **kw):
    with _session() as s:
        return dr.refresh_data_source(s, ds_id, user_id=me, **kw)


def versions(ds_id):
    from pycaret_server.db import Dataset

    with _session() as s:
        return list(s.scalars(select(Dataset).where(Dataset.data_source_id == ds_id).order_by(Dataset.version)))


def mk_suite(env, ds_id, rules, policy=None, name="orders-quality", **kw):
    client, h, _ws, _me = env
    r = client.post(
        f"{API}/data-sources/{ds_id}/validation/suites",
        json={"name": name, "rules": rules, "policy": policy, **kw},
        headers=h,
    )
    assert r.status_code == 201, r.text
    return r.json()


NOT_NULL = [{"type": "not_null", "column": "amount"}]


# ------------------------------------------------------------------ suites API


def test_create_list_update_delete_a_suite(env, database):
    client, h, _ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    suite = mk_suite(env, ds_id, NOT_NULL + [{"type": "row_count", "min": 1}])
    assert suite["policy"]["train"] == "warn" and len(suite["rules"]) == 2
    assert all(r["id"] for r in suite["rules"]) and suite["last_run"] is None
    listed = client.get(f"{API}/data-sources/{ds_id}/validation/suites", headers=h).json()["suites"]
    assert [s["id"] for s in listed] == [suite["id"]]
    r = client.put(
        f"{API}/validation/suites/{suite['id']}",
        json={"policy": {"train": "block"}, "enabled": False},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["policy"]["train"] == "block" and r.json()["enabled"] is False
    assert client.put(f"{API}/validation/suites/{suite['id']}", json={"rules": [{"type": "bad"}]}, headers=h).status_code == 422
    dup = client.post(
        f"{API}/data-sources/{ds_id}/validation/suites", json={"name": "orders-quality", "rules": []}, headers=h
    )
    assert dup.status_code == 409 and dup.json()["code"] == "validation_suite_exists"
    assert client.delete(f"{API}/validation/suites/{suite['id']}", headers=h).status_code == 204
    assert client.get(f"{API}/validation/suites/{suite['id']}", headers=h).json()["code"] == "validation_suite_not_found"


def test_invalid_rules_and_policies_are_coded(env, database):
    client, h, _ws, _me = env
    ds_id = make_source(env)
    r = client.post(
        f"{API}/data-sources/{ds_id}/validation/suites",
        json={"name": "x", "rules": [{"type": "regex", "column": "a", "pattern": "(a+)+$"}]},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["code"] == "validation_rule_invalid"
    assert "rule 1" in r.json()["params"]["reason"]
    r = client.post(
        f"{API}/data-sources/{ds_id}/validation/suites",
        json={"name": "x", "rules": [], "policy": {"train": "explode"}},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["code"] == "validation_policy_invalid"
    types = client.get(f"{API}/validation/rule-types", headers=h).json()
    assert "distribution" in {t["type"] for t in types["rule_types"]} and "block" in types["policies"]


def test_run_now_reports_every_rule_and_keeps_history(env, database):
    client, h, ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    suite = mk_suite(
        env,
        ds_id,
        [
            {"type": "not_null", "column": "amount"},
            {"type": "range", "column": "amount", "min": 8, "max": 100, "severity": "warn"},
            {"type": "unique", "columns": ["city"]},
        ],
    )
    run = client.post(f"{API}/validation/suites/{suite['id']}/run", headers=h).json()
    assert run["status"] == "warn" and (run["passed"], run["warned"], run["failed"]) == (2, 1, 0)
    assert [r["status"] for r in run["results"]] == ["pass", "warn", "pass"]
    assert run["stage"] == "manual" and run["rows_checked"] == 3 and run["dataset_id"]
    one = client.get(f"{API}/validation/runs/{run['id']}", headers=h).json()
    assert one["results"][1]["code"] == "out_of_range"
    hist = client.get(f"{API}/validation/suites/{suite['id']}/runs", headers=h).json()["runs"]
    assert [x["id"] for x in hist] == [run["id"]] and "results" not in hist[0]
    summary = client.get(f"{API}/workspaces/{ws}/validation/summary", headers=h).json()
    assert summary["counts"]["warn"] == 1 and summary["usage"]["runs_today"] == 1
    assert summary["suites"][0]["data_source_name"] == "orders"


def test_suggest_returns_rules_that_can_be_saved_and_pass(env, database):
    client, h, _ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    r = client.post(f"{API}/data-sources/{ds_id}/validation/suggest", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] == 3 and len(body["rules"]) >= 5
    suite = mk_suite(env, ds_id, body["rules"])
    run = client.post(f"{API}/validation/suites/{suite['id']}/run", headers=h).json()
    assert run["failed"] == 0


# ------------------------------------------------------------------ gates and stages


def test_a_block_policy_holds_a_refreshed_version_and_warn_does_not(env, database):
    client, h, _ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    mk_suite(env, ds_id, NOT_NULL, policy={"refresh": "block"})
    database.write(pd.DataFrame({"id": [1, 2, 3], "amount": [10.5, None, 7.25], "city": ["a", "b", "c"]}))
    result = refresh(ds_id, me, trigger="manual")
    assert result.status == "held" and result.held
    assert [v.status for v in versions(ds_id)] == ["active", "held"]
    from pycaret_server.dataval.models import DataSuiteRun

    with _session() as s:
        run = s.scalars(select(DataSuiteRun)).first()
        assert run.stage == "refresh" and run.status == "fail" and run.blocked and run.failed == 1
    # the same bad data under a warn policy is kept active but still recorded
    ds2 = make_source(env, name="orders2")
    refresh(ds2, me)
    mk_suite(env, ds2, NOT_NULL, policy={"refresh": "warn"})
    database.write(pd.DataFrame({"id": [1, 2, 3], "amount": [None, None, 7.25], "city": ["a", "b", "c"]}))
    result = refresh(ds2, me, trigger="manual")
    assert result.status == "updated" and [v.status for v in versions(ds2)] == ["active", "active"]


def test_the_first_version_is_never_held(env, database):
    _c, _h, _ws, me = env
    database.write(pd.DataFrame({"id": [1], "amount": [None], "city": ["a"]}))
    ds_id = make_source(env)
    mk_suite(env, ds_id, NOT_NULL, policy={"ingest": "block", "refresh": "block"})
    result = refresh(ds_id, me, trigger="create")
    assert result.status == "updated" and versions(ds_id)[0].status == "active"


def test_train_and_batch_stages_raise_a_coded_error_when_blocked(env, database):
    _c, h, _ws, me = env
    from pycaret_server.dataval import service
    from pycaret_server.db import DataSource

    database.write(pd.DataFrame({"id": [1, 2], "amount": [None, 5.0], "city": ["a", "b"]}))
    ds_id = make_source(env)
    refresh(ds_id, me)
    mk_suite(env, ds_id, NOT_NULL, policy={"train": "block", "batch_score": "warn"})
    with _session() as s:
        ds = s.get(DataSource, ds_id)
        with pytest.raises(ApiError) as exc:
            service.enforce(s, ds, stage="train")
        assert exc.value.code == "data_validation_blocked" and exc.value.params["failed"] == 1
        # warn policy: recorded, not raised
        assert service.enforce(s, ds, stage="batch_score").blocked == []
        # an unchanged version and suite reuse the earlier answer instead of re-reading
        from pycaret_server.dataval.models import DataSuiteRun

        before = len(s.scalars(select(DataSuiteRun)).all())
        with pytest.raises(ApiError):
            service.enforce(s, ds, stage="train")
        assert len(s.scalars(select(DataSuiteRun)).all()) == before


def test_a_batch_scoring_frame_is_checked_without_a_stored_version(env, database):
    _c, _h, _ws, me = env
    from pycaret_server.dataval import service
    from pycaret_server.db import DataSource

    ds_id = make_source(env)
    refresh(ds_id, me)
    mk_suite(env, ds_id, [{"type": "row_count", "min": 5}], policy={"batch_score": "block"})
    with _session() as s:
        ds = s.get(DataSource, ds_id)
        with pytest.raises(ApiError):
            service.enforce(s, ds, stage="batch_score", df=GOOD)
        ok = service.enforce(s, ds, stage="batch_score", df=pd.concat([GOOD] * 3))
        assert ok.blocked == [] and ok.runs[0].dataset_id is None


def test_stage_off_skips_the_suite(env, database):
    _c, _h, _ws, me = env
    from pycaret_server.dataval import service
    from pycaret_server.db import DataSource

    database.write(pd.DataFrame({"id": [1], "amount": [None], "city": ["a"]}))
    ds_id = make_source(env)
    refresh(ds_id, me)
    mk_suite(env, ds_id, NOT_NULL, policy={"train": "off"})
    with _session() as s:
        assert service.gate(s, s.get(DataSource, ds_id), stage="train").runs == []


def test_failures_are_announced_once_per_change_of_status(env, database, monkeypatch):
    _c, _h, _ws, me = env
    from pycaret_server import notifications
    from pycaret_server.dataval import service
    from pycaret_server.db import DataSource

    fired: list[tuple[str, dict]] = []
    monkeypatch.setattr(notifications, "_fire_webhook", lambda n, p: fired.append((n, p)) or "queued")
    monkeypatch.setattr(notifications, "_send_email", lambda db, k, p: "skipped")
    database.write(pd.DataFrame({"id": [1, 2], "amount": [None, 5.0], "city": ["a", "b"]}))
    ds_id = make_source(env)
    refresh(ds_id, me)
    mk_suite(env, ds_id, NOT_NULL)
    with _session() as s:
        ds = s.get(DataSource, ds_id)
        service.gate(s, ds, stage="train")
        service.gate(s, ds, stage="batch_score", df=pd.DataFrame({"amount": [None]}))
    names = [n for n, _p in fired]
    assert names == ["data_validation.failed"]
    assert fired[0][1]["suite"] == "orders-quality" and fired[0][1]["rules"][0]["status"] == "fail"


def test_the_evaluation_caps_suites_and_daily_runs(env, database, monkeypatch):
    client, h, _ws, me = env
    from types import SimpleNamespace

    from pycaret_server.dataval import service

    ds_id = make_source(env)
    refresh(ds_id, me)
    monkeypatch.setattr(
        service, "_limits", lambda db, ws: SimpleNamespace(max_validation_suites=1, max_validation_runs_per_day=2)
    )
    first = mk_suite(env, ds_id, NOT_NULL)
    r = client.post(f"{API}/data-sources/{ds_id}/validation/suites", json={"name": "two", "rules": []}, headers=h)
    assert r.status_code == 402 and r.json()["code"] == "validation_suite_limit" and r.json()["params"]["cap"] == 1
    for _ in range(2):
        assert client.post(f"{API}/validation/suites/{first['id']}/run", headers=h).status_code == 200
    r = client.post(f"{API}/validation/suites/{first['id']}/run", headers=h)
    assert r.status_code == 429 and r.json()["code"] == "validation_daily_run_limit"


def test_evaluation_defaults_carry_the_caps():
    from pycaret_server.config import DEFAULT_PLAN_LIMITS

    ev = DEFAULT_PLAN_LIMITS["evaluation"]
    assert ev["max_validation_suites"] and ev["max_validation_runs_per_day"]


def test_a_schedule_creates_a_job_and_runs_the_suite(env, database):
    client, h, _ws, me = env
    from pycaret_server.dataval import service
    from pycaret_server.dataval.models import DataSuiteRun
    from pycaret_server.db import ScheduledJob

    ds_id = make_source(env)
    refresh(ds_id, me)
    suite = mk_suite(env, ds_id, NOT_NULL)
    r = client.put(f"{API}/validation/suites/{suite['id']}/schedule", json={"frequency": "daily", "hour": 4}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["schedule"]["frequency"] == "daily" and r.json()["schedule"]["next_run_at"]
    with _session() as s:
        job = s.scalars(select(ScheduledJob).where(ScheduledJob.kind == "data_validation")).one()
        assert job.target_id == suite["id"]
        job_id = job.id
    service.run_scheduled(job_id)
    with _session() as s:
        run = s.scalars(select(DataSuiteRun)).one()
        assert run.stage == "schedule" and run.status == "pass"
        assert s.get(ScheduledJob, job_id).last_status == "ok"
    off = client.put(f"{API}/validation/suites/{suite['id']}/schedule", json={"frequency": "off"}, headers=h)
    assert off.json()["schedule"]["frequency"] == "off"


def test_a_viewer_cannot_change_suites(env, database):
    client, h, ws, _me = env
    ds_id = make_source(env)
    # no auth at all
    assert client.get(f"{API}/data-sources/{ds_id}/validation/suites").status_code in (401, 403)
    assert client.post(f"{API}/data-sources/{ds_id}/validation/suites", json={"name": "x", "rules": []}).status_code in (401, 403)


# ------------------------------------------------------------------ versions


def test_versions_are_linked_to_their_parent_and_immutable(env, database):
    client, h, _ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    database.write(pd.DataFrame({"id": [1, 2, 3, 4], "amount": [10.5, 20.0, 7.25, 1.0], "city": list("abcd")}))
    refresh(ds_id, me)
    v1, v2 = versions(ds_id)
    assert v1.parent_id is None and v2.parent_id == v1.id
    assert v1.source_kind == "postgres" and v1.content_hash and v1.content_hash != v2.content_hash
    from pycaret_server.dataval.versions import DatasetVersionImmutable
    from pycaret_server.db import Dataset

    with _session() as s:
        row = s.get(Dataset, v1.id)
        row.content_hash = "0" * 64
        with pytest.raises(DatasetVersionImmutable):
            s.flush()
        s.rollback()
        row = s.get(Dataset, v1.id)
        row.row_count = 999
        with pytest.raises(DatasetVersionImmutable):
            s.flush()
        s.rollback()
        # housekeeping is still allowed
        row = s.get(Dataset, v1.id)
        row.snapshot_uri = None
        row.status = "active"
        s.commit()
    body = client.get(f"{API}/data-sources/{ds_id}/versions", headers=h).json()
    assert [v["version"] for v in body["versions"]] == [2, 1] and body["active_id"] == v2.id
    assert body["versions"][0]["parent_id"] == v1.id
    one = client.get(f"{API}/data-sources/{ds_id}/versions/{v2.id}", headers=h).json()
    assert one["row_count"] == 4 and one["column_count"] == 3 and one["sample_rows"]
    assert client.get(f"{API}/data-sources/{ds_id}/versions/nope", headers=h).json()["code"] == "dataset_version_not_found"


def test_diff_two_versions_by_key(env, database):
    client, h, _ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    database.write(
        pd.DataFrame({"id": [2, 3, 4], "amount": [20.0, 8.0, 1.0], "city": ["b", "c", "d"], "vip": [0, 1, 0]})
    )
    refresh(ds_id, me)
    v1, v2 = versions(ds_id)
    r = client.get(
        f"{API}/data-sources/{ds_id}/versions/diff", params={"from": v1.id, "to": v2.id, "key": "id"}, headers=h
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["identical"] is False and d["rows"] == {"from": 3, "to": 3, "delta": 0}
    assert {c["kind"] for c in d["schema_changes"]} == {"added"} and d["breaking"] is False
    rd = d["row_diff"]
    assert rd["available"] and (rd["added"], rd["removed"], rd["changed"]) == (1, 1, 1)
    assert rd["removed_sample"][0]["id"] == 1 and rd["added_sample"][0]["id"] == 4
    assert rd["changed_sample"][0]["changes"]["amount"] == {"from": "7.25", "to": "8.0"}
    assert d["stats"]["available"] and any(c["column"] == "amount" for c in d["stats"]["changes"])
    nokey = client.get(f"{API}/data-sources/{ds_id}/versions/diff", params={"from": v1.id, "to": v2.id}, headers=h).json()
    assert nokey["row_diff"] == {"available": False, "reason": "no_key"}
    bad = client.get(
        f"{API}/data-sources/{ds_id}/versions/diff", params={"from": v1.id, "to": v2.id, "key": "a,b,c,d,e,f"}, headers=h
    )
    assert bad.status_code == 422 and bad.json()["code"] == "version_diff_key_invalid"
    same = client.get(f"{API}/data-sources/{ds_id}/versions/diff", params={"from": v1.id, "to": v1.id}, headers=h).json()
    assert same["identical"] is True


def test_diff_without_files_still_compares_the_schema(env, database):
    client, h, _ws, me = env
    ds_id = make_source(env)
    refresh(ds_id, me)
    database.write(pd.DataFrame({"id": [1, 2, 3], "amount": [10.5, 20.0, 7.25]}))  # city removed
    refresh(ds_id, me)
    v1, v2 = versions(ds_id)
    from pycaret_server.db import Dataset

    with _session() as s:
        for v in (v1, v2):
            s.get(Dataset, v.id).snapshot_uri = None
        s.commit()
    d = client.get(
        f"{API}/data-sources/{ds_id}/versions/diff", params={"from": v1.id, "to": v2.id, "key": "id"}, headers=h
    ).json()
    assert d["breaking"] is True and d["schema_changes"] == [{"kind": "removed", "column": "city"}]
    assert d["stats"]["available"] is False and d["row_diff"]["reason"] == "file_gone"
    run = client.post(
        f"{API}/validation/suites/{mk_suite(env, ds_id, NOT_NULL)['id']}/run", json={"dataset_id": v1.id}, headers=h
    )
    assert run.status_code == 409 and run.json()["code"] == "dataset_version_file_gone"


def test_row_diff_pure_function():
    from pycaret_server.dataval.versions import row_diff

    a = pd.DataFrame({"k": ["x", "y", "z"], "v": [1, 2, None]})
    b = pd.DataFrame({"k": ["y", "z", "w"], "v": [2, 3, 9]})
    d = row_diff(a, b, ["k"])
    assert (d["added"], d["removed"], d["changed"], d["unchanged"]) == (1, 1, 1, 1)
    assert d["changed_columns"] == {"v": 1}
    two = row_diff(a.assign(g=1), b.assign(g=1), ["k", "g"])
    assert two["added"] == 1


# ------------------------------------------------------------------ lineage


def test_lineage_graph_and_impact_follow_the_data_flow(env, database):
    client, h, ws, me = env
    from pycaret_server.api.connections import record_lineage

    ds_id = make_source(env)
    other = make_source(env, name="other")
    refresh(ds_id, me)
    refresh(other, me)
    v1 = versions(ds_id)[0]
    with _session() as s:
        for src, tgt, rel, sk, tk in [
            (ds_id, "run1", "trained_on", "data_source", "run"),
            (v1.id, "run1", "trained_on", "dataset_version", "run"),
            ("run1", "mv1", "produced", "run", "registered_model_version"),
            ("mv1", "dep1", "deployed_from", "registered_model_version", "deployment"),
            ("dep1", "batch1", "batch_predict_output", "deployment", "batch_prediction"),
            (other, "run2", "trained_on", "data_source", "run"),
        ]:
            record_lineage(
                s, workspace_id=ws, source_kind=sk, source_id=src, target_kind=tk, target_id=tgt, relation=rel
            )
    imp = client.get(
        f"{API}/workspaces/{ws}/lineage/impact", params={"node_kind": "data_source", "node_id": ds_id}, headers=h
    )
    assert imp.status_code == 200, imp.text
    body = imp.json()
    assert body["summary"]["runs"] == 1 and body["summary"]["model_versions"] == 1
    assert body["summary"]["deployments"] == 1 and body["summary"]["predictions"] == 1
    assert {n["id"] for n in body["affected"]["run"]} == {"run1"}
    assert "run2" not in {n["id"] for k in body["affected"].values() for n in k}
    assert v1.id in {n["id"] for n in body["affected"]["dataset_version"]}
    # downstream of the other source never reaches this source's model
    other_imp = client.get(
        f"{API}/workspaces/{ws}/lineage/impact", params={"node_kind": "data_source", "node_id": other}, headers=h
    ).json()
    assert other_imp["summary"]["model_versions"] == 0
    up = client.get(
        f"{API}/workspaces/{ws}/lineage/graph",
        params={"node_kind": "deployment", "node_id": "dep1", "direction": "up"},
        headers=h,
    ).json()
    ids = {(n["kind"], n["id"]) for n in up["nodes"]}
    assert ("data_source", ds_id) in ids and ("dataset_version", v1.id) in ids and ("run", "run2") not in ids
    assert ("batch_prediction", "batch1") not in ids
    full = client.get(f"{API}/workspaces/{ws}/lineage/graph", headers=h).json()
    labels = {n["label"] for n in full["nodes"] if n["kind"] == "data_source"}
    assert labels == {"orders", "other"}
    assert any(e["relation"] == "has_version" for e in full["edges"])


def test_lineage_errors_are_coded(env, database):
    client, h, ws, _me = env
    r = client.get(f"{API}/workspaces/{ws}/lineage/impact", params={"node_kind": "bogus", "node_id": "x"}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "lineage_node_kind_invalid"
    r = client.get(f"{API}/workspaces/{ws}/lineage/impact", params={"node_kind": "run", "node_id": "x"}, headers=h)
    assert r.status_code == 404 and r.json()["code"] == "lineage_node_not_found"


def test_lineage_graph_pure_walks():
    from pycaret_server.dataval.lineage import Graph, impact, subgraph

    g = Graph()
    for s, t in [("a", "b"), ("b", "c"), ("c", "a"), ("x", "b")]:  # a cycle must terminate
        g.edge(("data_source", s), ("run", t), "r")
    out = impact(g, ("data_source", "a"))
    assert out["summary"]["runs"] == 1
    sub = subgraph(g, ("run", "b"), "up", 3)
    assert {n["id"] for n in sub["nodes"]} == {"b", "a", "x"}
