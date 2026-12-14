"""Stored data contracts: check, history, alerts once per breach, freshness SLA, schedule, refresh hook."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest
from sqlalchemy import select
from test_transforms import API, QueryDriver, client, database, env, make_db_source, refresh, upload  # noqa: F401

from pycaret_server.data_doctor import contract as rules

DATA = pd.DataFrame({"id": [1, 2, 3], "amount": [1.5, 2.5, 3.5]})
NOW = datetime(2026, 12, 13, 12, tzinfo=UTC)


def _session():
    from pycaret_server.db import get_session

    return get_session()


@pytest.fixture
def hooks(monkeypatch):
    """Capture webhook and email notifications instead of sending them."""
    sent: list[tuple[str, dict]] = []
    from pycaret_server import notifications

    monkeypatch.setattr(notifications, "_fire_webhook", lambda event, payload: sent.append((event, payload)) or "queued")
    monkeypatch.setattr(notifications, "_send_email", lambda db, kind, payload: sent.append((kind, payload)) or "sent")
    return sent


def put(env, ds, spec, **extra):
    client, h, _ws, _me = env
    return client.put(f"{API}/data-sources/{ds}/contract", headers=h, json={"spec": spec, **extra})


def test_new_rules_volume_and_sla_are_pure_checks():
    df = DATA
    codes = lambda c, **kw: {v["code"] for v in rules.check_contract(df, c, NOW, **kw)}  # noqa: E731
    assert codes({"max_rows": 2}) == {"contract_too_many_rows"}
    assert codes({"max_row_change_pct": 10}, previous_rows=10) == {"contract_volume_change"}
    assert codes({"max_row_change_pct": 50}, previous_rows=4) == set()
    assert codes({"freshness_sla_hours": 1}, data_as_of=NOW - timedelta(hours=3)) == {"contract_sla_missed"}
    assert codes({"freshness_sla_hours": 5}, data_as_of=NOW - timedelta(hours=3)) == set()
    assert rules.validate_contract({"max_rows": -1})  # negative bounds are refused


def test_stored_contract_breach_alert_once_and_recovery(env, hooks):
    client, h, ws, _me = env
    ds = upload(env, "raw", DATA)
    assert client.get(f"{API}/data-sources/{ds}/contract", headers=h).json()["contract"] is None

    r = put(env, ds, {"min_rows": 10, "columns": [{"name": "id", "dtype": "int", "nullable": False}]})
    assert r.status_code == 200, r.text
    assert r.json()["alerts"] == {"webhook": True, "email": True}

    first = client.post(f"{API}/data-sources/{ds}/contract/check", headers=h).json()
    assert first["status"] == "breached" and first["alerted"] is True
    assert [v["code"] for v in first["violations"]] == ["contract_too_few_rows"]
    assert first["violations"][0]["message_es"]
    kinds = [k for k, _p in hooks]
    assert kinds == ["data_contract.breached", "data_contract_breached"]
    assert hooks[0][1]["violations"][0]["code"] == "contract_too_few_rows" and hooks[0][1]["data_source_id"] == ds

    # the same breach is not announced again
    second = client.post(f"{API}/data-sources/{ds}/contract/check", headers=h).json()
    assert second["status"] == "breached" and second["alerted"] is False
    assert len(hooks) == 2
    assert second["contract"]["breach_checks"] == 2 and second["contract"]["breach_since"]

    # fix the contract: back to normal, announced once
    put(env, ds, {"min_rows": 2})
    third = client.post(f"{API}/data-sources/{ds}/contract/check", headers=h).json()
    assert third["status"] == "ok" and third["alerted"] is True
    assert [k for k, _p in hooks][2:] == ["data_contract.recovered", "data_contract_recovered"]
    assert third["contract"]["breach_since"] is None

    hist = client.get(f"{API}/data-sources/{ds}/contract/checks", headers=h).json()
    assert [c["status"] for c in hist["items"]] == ["ok", "breached", "breached"]
    listed = client.get(f"{API}/workspaces/{ws}/data-contracts", headers=h).json()
    assert listed["total"] == 1 and listed["items"][0]["last_status"] == "ok"


def test_alert_channels_can_be_switched_off(env, hooks):
    client, h, _ws, _me = env
    ds = upload(env, "raw", DATA)
    put(env, ds, {"min_rows": 10}, alerts={"webhook": False, "email": False})
    row = client.post(f"{API}/data-sources/{ds}/contract/check", headers=h).json()
    assert row["status"] == "breached" and hooks == []


def test_freshness_sla_and_badge(env, hooks):
    client, h, ws, _me = env
    ds = upload(env, "raw", DATA)
    put(env, ds, {"freshness_sla_hours": 6})
    ok = client.post(f"{API}/data-sources/{ds}/contract/check", headers=h).json()
    assert ok["status"] == "ok"
    assert client.get(f"{API}/data-sources/{ds}/contract", headers=h).json()["freshness"]["status"] == "fresh"

    from pycaret_server.db import Dataset, DataSource

    old = datetime.now(UTC) - timedelta(hours=30)
    with _session() as s:
        d = s.get(DataSource, ds)
        d.created_at = old
        d.last_refresh_at = old
        cfg = dict(d.config or {})
        cfg["uploaded_at"] = old.isoformat()
        d.config = cfg
        for v in s.scalars(select(Dataset).where(Dataset.data_source_id == ds)):
            v.created_at = old
        s.commit()
    late = client.post(f"{API}/data-sources/{ds}/contract/check", headers=h).json()
    assert late["status"] == "breached" and late["violations"][0]["code"] == "contract_sla_missed"
    assert late["age_hours"] and late["age_hours"] > 29
    fresh = client.get(f"{API}/workspaces/{ws}/data-freshness", headers=h).json()["items"]
    row = next(i for i in fresh if i["data_source_id"] == ds)
    assert row["status"] == "stale" and row["sla_hours"] == 6 and row["contract_status"] == "breached"
    # a dataset without a contract reports an age but no verdict
    other = upload(env, "plain", DATA)
    row2 = next(i for i in client.get(f"{API}/workspaces/{ws}/data-freshness", headers=h).json()["items"] if i["data_source_id"] == other)
    assert row2["status"] == "no_sla" and row2["has_contract"] is False


def test_invalid_contract_and_cap(env, monkeypatch):
    client, h, _ws, _me = env
    ds = upload(env, "raw", DATA)
    bad = put(env, ds, {"columns": [{"name": "id", "dtype": "nope"}]})
    assert bad.status_code == 422 and bad.json()["code"] == "contract_invalid" and bad.json()["params"]["problems"]
    empty = put(env, ds, {})
    assert empty.status_code == 422 and empty.json()["code"] == "contract_invalid"

    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    monkeypatch.setattr(plans, "_workspace_limits", lambda db, w: ("free", PlanLimits(max_data_contracts=1)))
    assert put(env, ds, {"min_rows": 1}).status_code == 200
    second = upload(env, "raw2", DATA)
    r = put(env, second, {"min_rows": 1})
    assert r.status_code == 402
    assert r.json()["code"] == "contract_limit_reached"
    # replacing the contract of the first dataset is still fine
    assert put(env, ds, {"min_rows": 2}).status_code == 200
    assert client.delete(f"{API}/data-sources/{ds}/contract", headers=env[1]).status_code == 204
    assert client.get(f"{API}/data-sources/{ds}/contract", headers=env[1]).json()["contract"] is None


def test_schedule_runs_the_check(env, hooks):
    client, h, _ws, _me = env
    ds = upload(env, "raw", DATA)
    put(env, ds, {"min_rows": 10})
    r = client.put(f"{API}/data-sources/{ds}/contract/schedule", headers=h, json={"frequency": "hourly"})
    assert r.status_code == 200 and r.json()["schedule"]["frequency"] == "hourly" and r.json()["schedule"]["next_run_at"]
    from pycaret_server.contracts import service as contracts
    from pycaret_server.db import ScheduledJob

    with _session() as s:
        job = s.scalar(select(ScheduledJob).where(ScheduledJob.kind == "data_contract_check"))
        assert job is not None
        job_id = job.id
    contracts.run_scheduled(job_id)
    hist = client.get(f"{API}/data-sources/{ds}/contract/checks", headers=h).json()["items"]
    assert hist[0]["trigger"] == "schedule" and hist[0]["status"] == "breached"
    off = client.put(f"{API}/data-sources/{ds}/contract/schedule", headers=h, json={"frequency": "off"}).json()
    assert off["schedule"]["frequency"] == "off"


def test_refresh_checks_the_contract(env, database, hooks):
    client, h, _ws, me = env
    src = make_db_source(env)
    put(env, src, {"min_rows": 10, "freshness_sla_hours": 1})
    refresh(src, me)
    hist = client.get(f"{API}/data-sources/{src}/contract/checks", headers=h).json()["items"]
    assert len(hist) == 1 and hist[0]["trigger"] == "refresh" and hist[0]["status"] == "breached"
    assert [v["code"] for v in hist[0]["violations"]] == ["contract_too_few_rows"]
    # opt out: no check on refresh
    put(env, src, {"min_rows": 10}, check_on_refresh=False)
    database.write(pd.DataFrame({"id": [1, 2, 3, 4], "v": [1, 2, 3, 4], "u": [1, 2, 3, 4]}))
    refresh(src, me)
    assert len(client.get(f"{API}/data-sources/{src}/contract/checks", headers=h).json()["items"]) == 1


def test_model_run_checks_the_contract_of_its_output(env, hooks):
    client, h, ws, _me = env
    upload(env, "raw", DATA)
    r = client.post(f"{API}/workspaces/{ws}/transforms/models", headers=h, json={"name": "m", "sql": "select id, amount from [[data:raw]]"})
    assert r.status_code == 201
    from test_transforms import run_models

    run_models(env, models=["m"])
    out = client.get(f"{API}/workspaces/{ws}/transforms/models", headers=h).json()["items"][0]["data_source_id"]
    put(env, out, {"min_rows": 100})
    client.put(f"{API}/transforms/models/{r.json()['id']}", headers=h, json={"sql": "select id, amount, 1 as extra from [[data:raw]]"})
    run_models(env, models=["m"])
    hist = client.get(f"{API}/data-sources/{out}/contract/checks", headers=h).json()["items"]
    assert hist[0]["trigger"] == "transform" and hist[0]["status"] == "breached"
    assert any(k == "data_contract.breached" for k, _p in hooks)


def test_suggest_is_advisory(env):
    client, h, _ws, _me = env
    ds = upload(env, "raw", DATA)
    r = client.post(f"{API}/data-sources/{ds}/contract/suggest", headers=h)
    assert r.status_code == 200 and r.json()["advisory"] is True
    spec = r.json()["spec"]
    assert {c["name"] for c in spec["columns"]} == {"id", "amount"} and spec["min_rows"] == 1
    assert client.get(f"{API}/data-sources/{ds}/contract", headers=h).json()["contract"] is None  # nothing stored
