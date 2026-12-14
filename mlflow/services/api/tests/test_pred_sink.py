"""Predictions and model health as data: sink, data sources, health, dashboards, reports, write-back, caps."""

from __future__ import annotations

import io
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest
from _project_world import add_user, client, make_world  # noqa: F401
from sqlalchemy import create_engine, select

API = "/api/v1"


def _world(client):
    from pycaret_server.db import Deployment, Pipeline
    from pycaret_server.db import session as sess_mod

    w = make_world(client)
    with sess_mod.session_factory() as db:
        p = Pipeline(workspace_id=w.ws, name="m", stored_path="x", created_by=w.ids["admin"])
        db.add(p)
        db.flush()
        d = Deployment(
            workspace_id=w.ws, pipeline_id=p.id, endpoint_slug="churn-v1", status="active",
            auth_mode="workspace", created_by=w.ids["admin"],
            decision_rule={"positive_class": "yes", "threshold": 0.5},
        )
        db.add(d)
        db.commit()
        return w, d.id


def _scored(n=4):
    model_input = pd.DataFrame({"cust": [f"c{i}" for i in range(n)], "region": ["n", "s"] * (n // 2), "age": range(n)})
    scored = pd.DataFrame(
        {"prediction": ["yes", "no"] * (n // 2), "probability_yes": [0.9, 0.2] * (n // 2), "decision": ["yes", "no"] * (n // 2)}
    )
    return model_input, scored


def _enable(client, w, dep, **body):
    body = {"sources": ["batch", "schedule", "online"], "id_column": "cust", "extra_columns": ["region"], **body}
    r = client.put(f"{API}/deployments/{dep}/prediction-sink", json=body, headers=w.h("admin"))
    assert r.status_code == 200, r.text
    return r.json()


def _run(dep, source="batch", source_id="b1", n=4, reasons=None):
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod
    from pycaret_server.pred_sink import hooks

    mi, sc = _scored(n)
    with sess_mod.session_factory() as db:
        d = db.get(Deployment, dep)
        return hooks.after_scored(db, d, source=source, source_id=source_id, monitor={"model_input": mi, "scored": sc}, reasons=reasons)


def _csv(client, w, ds_id) -> pd.DataFrame:
    from pycaret_server.datasources.uploads import read_upload_bytes
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        ds = db.get(DataSource, ds_id)
        return pd.read_csv(io.BytesIO(read_upload_bytes(ds.config, workspace_id=ds.workspace_id, db=db)))


def test_enable_creates_two_managed_data_sources_and_a_lineage_edge(client):
    w, dep = _world(client)
    out = _enable(client, w, dep)
    assert out["configured"] and out["table_name"] == "predictions_churn_v1"
    assert out["data_source_id"] and out["health_data_source_id"]
    names = {d["name"] for d in client.get(f"{API}/workspaces/{w.ws}/data-sources", headers=w.h("admin")).json()}
    assert {"predictions_churn_v1", "model_health_churn_v1"} <= names
    from pycaret_server.db import Lineage
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        edges = db.scalars(select(Lineage).where(Lineage.source_id == dep, Lineage.relation == "published_to")).all()
        assert {e.target_id for e in edges} == {out["data_source_id"], out["health_data_source_id"]}


def test_batch_rows_are_kept_and_published(client):
    w, dep = _world(client)
    out = _enable(client, w, dep)
    got = _run(dep)
    assert got["added"] == 4 and got["capped"] == 0
    df = _csv(client, w, out["data_source_id"])
    assert len(df) == 4
    assert {"prediction_id", "business_id", "score", "decision", "model_version", "trace_id", "attr_region"} <= set(df.columns)
    assert df["business_id"].tolist() == ["c0", "c1", "c2", "c3"]
    assert df["score"].tolist() == [0.9, 0.2, 0.9, 0.2]  # probability of the positive class
    assert set(df["trace_id"]) == {"b1"} and set(df["source"]) == {"batch"}


def test_rerunning_the_same_run_adds_nothing(client):
    w, dep = _world(client)
    _enable(client, w, dep)
    assert _run(dep)["added"] == 4
    again = _run(dep)
    assert again["added"] == 0 and again["skipped"] == 4


def test_a_source_that_is_off_is_ignored(client):
    w, dep = _world(client)
    _enable(client, w, dep, sources=["schedule"])
    assert _run(dep, source="batch") is None
    assert _run(dep, source="schedule", source_id="r1")["added"] == 4


def test_reason_codes_are_kept(client):
    w, dep = _world(client)
    out = _enable(client, w, dep)
    reasons = pd.DataFrame({"reason_1_code": ["R1", "", "R1", ""], "reason_2_code": ["R2", "", "", ""]})
    _run(dep, reasons=reasons)
    df = _csv(client, w, out["data_source_id"])
    assert df["reason_codes"].tolist()[0] == "R1;R2" and pd.isna(df["reason_codes"].tolist()[1])


def test_online_logs_are_folded_in_once(client):
    from pycaret_server.db import PredictionLog
    from pycaret_server.db import session as sess_mod
    from pycaret_server.pred_sink import service

    w, dep = _world(client)
    out = _enable(client, w, dep)
    with sess_mod.session_factory() as db:
        db.add(PredictionLog(
            deployment_id=dep, workspace_id=w.ws, request_id="req-1", trace_id="trace-1", n_rows=2, status="ok",
            request_sample=[{"cust": "x1", "region": "n"}, {"cust": "x2", "region": "s"}],
            response_sample=[{"prediction": "yes", "probability_yes": 0.8}, {"prediction": "no", "probability_yes": 0.1}],
            created_at=datetime.now(UTC) + timedelta(seconds=5),
        ))
        db.commit()
    r = client.post(f"{API}/deployments/{dep}/prediction-sink/sync", headers=w.h("admin"))
    assert r.status_code == 200, r.text
    assert r.json()["result"]["added"] == 2
    again = client.post(f"{API}/deployments/{dep}/prediction-sink/sync", headers=w.h("admin")).json()["result"]
    assert again["added"] == 0
    df = _csv(client, w, out["data_source_id"])
    assert df["business_id"].tolist() == ["x1", "x2"] and set(df["trace_id"]) == {"trace-1"} and set(df["source"]) == {"online"}
    with sess_mod.session_factory() as db:
        assert service.count_rows(db, service.get_sink(db, dep)) == 2


def test_failed_online_calls_are_not_kept(client):
    from pycaret_server.db import PredictionLog
    from pycaret_server.db import session as sess_mod

    w, dep = _world(client)
    _enable(client, w, dep)
    with sess_mod.session_factory() as db:
        db.add(PredictionLog(deployment_id=dep, workspace_id=w.ws, request_id="e", n_rows=1, status="error",
                             request_sample=[{"cust": "z"}], response_sample=None,
                             created_at=datetime.now(UTC) + timedelta(seconds=5)))
        db.commit()
    assert client.post(f"{API}/deployments/{dep}/prediction-sink/sync", headers=w.h("admin")).json()["result"]["added"] == 0


def test_health_table_has_a_row_per_day_with_the_numbers(client):
    from pycaret_server.db import DriftReport, PredictionLog
    from pycaret_server.db import session as sess_mod

    w, dep = _world(client)
    now = datetime.now(UTC)
    with sess_mod.session_factory() as db:
        for i, (lat, st) in enumerate([(10.0, "ok"), (20.0, "ok"), (None, "error")]):
            db.add(PredictionLog(deployment_id=dep, workspace_id=w.ws, request_id=f"h{i}", n_rows=5, status=st,
                                 latency_ms=lat, created_at=now))
        db.add(DriftReport(deployment_id=dep, window_start=now - timedelta(days=1), window_end=now, drift_score=0.31,
                           drift_status="moderate", feature_drift_json={}, created_by=w.ids["admin"]))
        db.commit()
    r = client.get(f"{API}/deployments/{dep}/health?days=7", headers=w.h("admin"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["rows"]) == 7
    today = body["rows"][-1]
    assert today["requests"] == 3 and today["rows_scored"] == 15 and today["errors"] == 1
    assert today["error_rate"] == pytest.approx(0.3333, abs=1e-3) and today["latency_p95_ms"] == pytest.approx(19.5)
    assert today["drift_status"] == "moderate" and today["drift_score"] == pytest.approx(0.31)
    assert body["rows"][0]["requests"] == 0 and body["rows"][0]["error_rate"] is None
    assert body["kpis"]["volume"] == 15 and body["kpis"]["drift_status"] == "moderate"


def test_health_data_source_is_republished(client):
    w, dep = _world(client)
    out = _enable(client, w, dep)
    df = _csv(client, w, out["health_data_source_id"])
    assert len(df) == 90 and {"date", "day", "rows_scored", "latency_p95_ms", "drift_status", "cost"} <= set(df.columns)


def test_retention_removes_old_rows(client):
    from pycaret_server.db import session as sess_mod
    from pycaret_server.pred_sink import service
    from pycaret_server.pred_sink.models import PredSinkRow

    w, dep = _world(client)
    _enable(client, w, dep, retention_days=7)
    _run(dep)
    with sess_mod.session_factory() as db:
        sink = service.get_sink(db, dep)
        for r in db.scalars(select(PredSinkRow)).all():
            r.day = (datetime.now(UTC) - timedelta(days=30)).date()
        db.commit()
        assert service.prune(db, sink) == 4 and service.count_rows(db, sink) == 0


def test_daily_row_cap_keeps_the_rest_out(client, monkeypatch):
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    w, dep = _world(client)
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, wid: ("evaluation", PlanLimits(max_pred_sink_rows_per_day=3)))
    _enable(client, w, dep)
    got = _run(dep, n=4)
    assert got["added"] == 3 and got["capped"] == 1
    assert _run(dep, source_id="b2")["added"] == 0


def test_sink_count_cap_and_usage_rows(client, monkeypatch):
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    w, dep = _world(client)
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, wid: ("evaluation", PlanLimits(max_pred_sinks=0)))
    r = client.put(f"{API}/deployments/{dep}/prediction-sink", json={"sources": ["batch"]}, headers=w.h("admin"))
    assert r.status_code == 402 and r.json()["code"] == "pred_sink_limit_reached"


def test_default_evaluation_caps_exist():
    from pycaret_server.config import DEFAULT_PLAN_LIMITS, PlanLimits

    ev = DEFAULT_PLAN_LIMITS["evaluation"]
    assert ev["max_pred_sinks"] == 5 and ev["max_pred_sink_rows_per_day"] == 100_000
    assert {"max_pred_sinks", "max_pred_sink_rows_per_day", "max_pred_sink_retention_days", "max_pred_sink_destinations"} <= set(PlanLimits.model_fields)


def test_roles_viewers_read_but_cannot_change(client):
    w, dep = _world(client)
    _enable(client, w, dep)
    assert client.get(f"{API}/deployments/{dep}/prediction-sink", headers=w.h("wsviewer")).status_code == 200
    assert client.put(f"{API}/deployments/{dep}/prediction-sink", json={"enabled": False}, headers=w.h("wsviewer")).status_code == 403
    assert client.get(f"{API}/deployments/{dep}/prediction-sink", headers=w.h("outsider")).status_code == 403


def test_row_security_filters_the_preview_and_the_sql_editor(client):
    from pycaret_server.db import RlsPolicy
    from pycaret_server.db import session as sess_mod

    w, dep = _world(client)
    out = _enable(client, w, dep)
    _run(dep)
    uid, h = add_user(w.ws, "analyst-n@example.com", "viewer")
    with sess_mod.session_factory() as db:
        db.add(RlsPolicy(workspace_id=w.ws, name="region", target_kind="data_source", target_id=out["data_source_id"],
                         column="attr_region", op="eq", value_source={"literal": ["n"]},
                         subjects=[{"type": "user", "id": uid}], created_by=w.ids["admin"]))
        db.commit()
    rows = client.get(f"{API}/deployments/{dep}/prediction-sink/rows", headers=h)
    assert rows.status_code == 200, rows.text
    body = rows.json()
    col = body["columns"].index("attr_region")
    assert {r[col] for r in body["rows"]} == {"n"} and len(body["rows"]) == 2
    q = client.post(f"{API}/workspaces/{w.ws}/queries/run", headers=h,
                    json={"data_source_id": out["data_source_id"], "sql": "SELECT business_id, attr_region FROM data"})
    assert q.status_code == 200, q.text
    assert {r[1] for r in q.json()["rows"]} == {"n"}
    admin_rows = client.get(f"{API}/deployments/{dep}/prediction-sink/rows", headers=w.h("admin")).json()["rows"]
    assert len(admin_rows) == 4


# ------------------------------------------------------------------ dashboards and reports


def test_model_in_production_dashboard_renders(client):
    w, dep = _world(client)
    _enable(client, w, dep)
    _run(dep)
    r = client.post(f"{API}/deployments/{dep}/prediction-sink/dashboard", headers=w.h("admin"))
    assert r.status_code == 201, r.text
    dash = r.json()["dashboard_id"]
    out = client.get(f"{API}/dashboards/{dash}/render", headers=w.h("admin"))
    assert out.status_code == 200, out.text
    panels = {p["id"]: p for p in out.json()["panels"]}
    assert panels["rows"]["error"] is None and panels["by-decision"]["error"] is None
    assert sum(r[-1] for r in panels["by-decision"]["rows"]) == 4


def test_dashboard_kpi_panel_reads_the_deployment_live(client):
    from pycaret_server.db import PredictionLog
    from pycaret_server.db import session as sess_mod

    w, dep = _world(client)
    with sess_mod.session_factory() as db:
        db.add(PredictionLog(deployment_id=dep, workspace_id=w.ws, request_id="k1", n_rows=7, status="ok", latency_ms=5.0))
        db.commit()
    spec = {"title": "Live", "panels": [
        {"id": "vol", "kind": "kpi", "title": "Rows", "kpi_source": {"deployment_id": dep, "measure": "volume", "days": 7}},
        {"id": "line", "kind": "line", "title": "Per day", "kpi_source": {"deployment_id": dep, "measure": "requests", "days": 7}},
    ]}
    c = client.post(f"{API}/workspaces/{w.ws}/dashboards", json={"spec": spec}, headers=w.h("admin"))
    assert c.status_code == 201, c.text
    out = client.get(f"{API}/dashboards/{c.json()['id']}/render", headers=w.h("admin")).json()
    p = {x["id"]: x for x in out["panels"]}
    assert p["vol"]["error"] is None and p["vol"]["value"] == 7
    assert p["line"]["error"] is None and len(p["line"]["rows"]) == 7


@pytest.mark.parametrize("bad", [{"deployment_id": "x", "measure": "nope"}, {"deployment_id": "x", "measure": "volume", "days": 0},
                                 {"measure": "volume"}, {"deployment_id": "x", "measure": "volume", "z": 1}])
def test_dashboard_kpi_source_is_validated(bad):
    from pycaret_server.dashboards import spec as specmod

    with pytest.raises(specmod.SpecError):
        specmod.validate({"title": "t", "panels": [{"id": "a", "kind": "kpi", "title": "x", "kpi_source": bad}]})


def test_report_kind_deployment_kpi(client):
    w, dep = _world(client)
    body = {
        "name": "Volume", "source": {"kind": "deployment_kpi", "deployment_id": dep, "measure": "volume", "days": 7},
        "timetable": {"frequency": "daily", "hour": 8, "minute": 0}, "delivery": {"email": {"enabled": True, "user_ids": [w.ids["admin"]]}, "webhook": {"enabled": False}},
    }
    r = client.post(f"{API}/workspaces/{w.ws}/report-schedules", json=body, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    assert r.json()["source"]["measure"] == "volume"
    bad = client.post(f"{API}/workspaces/{w.ws}/report-schedules", headers=w.h("admin"),
                      json={**body, "source": {**body["source"], "measure": "bogus"}})
    assert bad.status_code == 422


def test_report_source_renders_kpi_value(client):
    from pycaret_server.analyst_reports import sources
    from pycaret_server.db import PredictionLog, ReportSchedule
    from pycaret_server.db import session as sess_mod

    w, dep = _world(client)
    with sess_mod.session_factory() as db:
        db.add(PredictionLog(deployment_id=dep, workspace_id=w.ws, request_id="r1", n_rows=9, status="ok", latency_ms=3.0))
        sched = ReportSchedule(workspace_id=w.ws, name="v", source={"kind": "deployment_kpi", "deployment_id": dep, "measure": "volume", "days": 3},
                               timetable={"frequency": "daily"}, created_by=w.ids["admin"])
        db.add(sched)
        db.commit()
        content = sources.build_source(db, sched).render()
    assert content.value == 9 and len(content.rows) == 3


# ------------------------------------------------------------------ write-back


@pytest.fixture
def target(monkeypatch):
    """A SQLite database standing in for the customer's: ``open_write_conn`` yields it."""
    from pycaret_server.datasources import write_frame as wf

    eng = create_engine("sqlite://")
    holder = {"conn": eng.connect()}

    @contextmanager
    def fake(kind, config, secret):
        yield wf.WriteConn(kind="sqlite", native=holder["conn"])

    monkeypatch.setattr(wf, "open_write_conn", fake)
    yield holder["conn"]
    holder["conn"].close()


def _connection(w, kind="postgres"):
    from pycaret_server.db import Connection
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        c = Connection(workspace_id=w.ws, name=f"cust-{kind}", kind=kind, config={"host": "db.example.test", "database": "x"}, created_by=w.ids["admin"])
        db.add(c)
        db.commit()
        return c.id


def _dest_body(cid, **kw):
    return {"connection_id": cid, "target_table": "public.ml_predictions", "mode": "merge", **kw}


def test_destination_needs_an_admin_opt_in(client):
    w, dep = _world(client)
    _enable(client, w, dep)
    cid = _connection(w)
    r = client.post(f"{API}/deployments/{dep}/prediction-sink/destinations", json=_dest_body(cid), headers=w.h("admin"))
    assert r.status_code == 403 and r.json()["code"] == "pred_sink_write_not_enabled"
    got = client.get(f"{API}/workspaces/{w.ws}/connections/{cid}/write-back", headers=w.h("admin")).json()
    assert got["enabled"] is False and got["supported"] is True
    # a non-admin cannot turn it on
    assert client.put(f"{API}/workspaces/{w.ws}/connections/{cid}/write-back", json={"enabled": True}, headers=w.h("editor")).status_code == 403


def test_unsupported_connection_kinds_are_refused(client):
    w, dep = _world(client)
    _enable(client, w, dep)
    cid = _connection(w, "oracle")
    assert client.put(f"{API}/workspaces/{w.ws}/connections/{cid}/write-back", json={"enabled": True}, headers=w.h("admin")).status_code == 422


def test_merge_write_back_end_to_end(client, target):
    from sqlalchemy import text

    w, dep = _world(client)
    _enable(client, w, dep)
    cid = _connection(w)
    assert client.put(f"{API}/workspaces/{w.ws}/connections/{cid}/write-back", json={"enabled": True, "allowed_schema": "public"},
                      headers=w.h("admin")).status_code == 200
    bad = client.post(f"{API}/deployments/{dep}/prediction-sink/destinations", json=_dest_body(cid, target_table="other.t"), headers=w.h("admin"))
    assert bad.status_code == 403 and bad.json()["code"] == "pred_sink_write_schema_not_allowed"
    # SQLite has no schemas: attach one so ``public.ml_predictions`` resolves.
    target.execute(text("ATTACH DATABASE ':memory:' AS public"))
    r = client.post(f"{API}/deployments/{dep}/prediction-sink/destinations", json=_dest_body(cid), headers=w.h("admin"))
    assert r.status_code == 201, r.text
    dest = r.json()
    assert dest["keys"] == ["prediction_id"]
    _run(dep)  # the hook pushes after a run
    n = target.execute(text("SELECT COUNT(*) FROM public.ml_predictions")).scalar()
    assert n == 4
    # a second run with the same row keys merges instead of duplicating; a new run appends
    again = client.post(f"{API}/prediction-sink-destinations/{dest['id']}/push", headers=w.h("admin"))
    assert again.status_code == 200 and again.json()["destination"]["last_status"] == "ok"
    _run(dep, source_id="b2")
    assert target.execute(text("SELECT COUNT(*) FROM public.ml_predictions")).scalar() == 8
    row = target.execute(text("SELECT business_id, decision, model_version FROM public.ml_predictions ORDER BY business_id LIMIT 1")).one()
    assert row[0] == "c0" and row[1] == "yes"
    lst = client.get(f"{API}/deployments/{dep}/prediction-sink/destinations", headers=w.h("admin")).json()
    assert lst["items"][0]["last_rows"] == 4 and "snowflake" in lst["kinds"]


def test_write_failure_is_recorded_not_raised(client, target, monkeypatch):
    from pycaret_server.pred_sink import writeback

    w, dep = _world(client)
    _enable(client, w, dep)
    cid = _connection(w)
    client.put(f"{API}/workspaces/{w.ws}/connections/{cid}/write-back", json={"enabled": True}, headers=w.h("admin"))
    r = client.post(f"{API}/deployments/{dep}/prediction-sink/destinations", headers=w.h("admin"),
                    json={"connection_id": cid, "target_table": "preds", "mode": "append", "create_table": False})
    assert r.status_code == 201, r.text
    got = _run(dep)  # the target table does not exist and creating is off
    assert got["added"] == 4
    d = client.get(f"{API}/deployments/{dep}/prediction-sink/destinations", headers=w.h("admin")).json()["items"][0]
    assert d["last_status"] == "error" and d["last_error_code"] == "write_table_missing" and d["pushed_flush"] == 0
    assert writeback.KINDS


def test_destination_cap(client, monkeypatch):
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    w, dep = _world(client)
    _enable(client, w, dep)
    cid = _connection(w)
    client.put(f"{API}/workspaces/{w.ws}/connections/{cid}/write-back", json={"enabled": True}, headers=w.h("admin"))
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, wid: ("evaluation", PlanLimits(max_pred_sink_destinations=0)))
    r = client.post(f"{API}/deployments/{dep}/prediction-sink/destinations", json=_dest_body(cid), headers=w.h("admin"))
    assert r.status_code == 402 and r.json()["code"] == "pred_sink_destination_limit"


def test_merge_needs_known_keys(client):
    w, dep = _world(client)
    _enable(client, w, dep)
    cid = _connection(w)
    client.put(f"{API}/workspaces/{w.ws}/connections/{cid}/write-back", json={"enabled": True}, headers=w.h("admin"))
    r = client.post(f"{API}/deployments/{dep}/prediction-sink/destinations", json=_dest_body(cid, keys=["nope"]), headers=w.h("admin"))
    assert r.status_code == 422 and r.json()["code"] == "write_keys_missing"


def test_usage_counters(client):
    from pycaret_server.api import billing
    from pycaret_server.db import session as sess_mod

    w, dep = _world(client)
    _enable(client, w, dep)
    _run(dep)
    with sess_mod.session_factory() as db:
        assert billing._pred_sink_count(db, w.ws) == 1  # noqa: SLF001
        assert billing._pred_sink_rows_today(db, w.ws) == 4  # noqa: SLF001
    from pycaret_server.api.billing import UsageItem

    item = UsageItem(key="pred_sink_rows_today", label="x", current=4, max=None, unit="count", period="day")
    assert item.period == "day"


def test_disable_keeps_the_data(client):
    w, dep = _world(client)
    out = _enable(client, w, dep)
    _run(dep)
    r = client.delete(f"{API}/deployments/{dep}/prediction-sink", headers=w.h("admin"))
    assert r.status_code == 200 and r.json()["enabled"] is False
    assert _run(dep, source_id="b9") is None
    assert len(_csv(client, w, out["data_source_id"])) == 4


def test_workspace_list(client):
    w, dep = _world(client)
    _enable(client, w, dep)
    items = client.get(f"{API}/workspaces/{w.ws}/prediction-sinks", headers=w.h("admin")).json()["items"]
    assert [i["table_name"] for i in items] == ["predictions_churn_v1"]
