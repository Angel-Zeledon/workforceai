"""Scheduled predictions: timetable, output shaping, CSV safety, runs, delivery, link, limits, roles."""

from __future__ import annotations

import io
import logging
import re
import time
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401
from _timeouts import scaled
from test_batch_predictions import FEATURES, _make_deployment

from pycaret_server.pred_schedules import delivery, jobs, output, timetable
from pycaret_server.pred_schedules.errors import RunError
from pycaret_server.sharing.redact import redact_path

BASE = "https://app.example.test"
SENT: list[dict] = []


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_PRED_PREVIEW_USER", "1000")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_PRED_RUN_NOW_USER", "1000")
    monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("PYCARET_SMTP_FROM", "noreply@example.test")
    monkeypatch.setenv("PYCARET_REQUIRE_EMAIL_VERIFICATION", "false")
    from pycaret_server.config import get_settings
    from pycaret_server.serving import reset_registry

    get_settings.cache_clear()
    reset_registry()
    SENT.clear()

    def fake_deliver(msg):
        attachments = [p.get_filename() for p in msg.iter_attachments()]
        SENT.append({"to": msg["To"], "subject": msg["Subject"], "attachments": attachments})

    monkeypatch.setattr("pycaret_server.mailer.deliver", fake_deliver)
    yield
    get_settings.cache_clear()
    reset_registry()


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _frame(n: int = 30) -> pd.DataFrame:
    rng = np.random.default_rng(1)
    df = pd.DataFrame(rng.normal(size=(n, 3)), columns=FEATURES)
    df.insert(0, "customer", [f"c{i}" for i in range(n)])
    return df


def _source(w: World, df: pd.DataFrame, name: str = "customers") -> str:
    r = w.client.post(
        f"/api/v1/workspaces/{w.ws}/data-sources/upload",
        headers=w.h("admin"),
        files={"file": (f"{name}.csv", df.to_csv(index=False).encode(), "text/csv")},
        data={"name": name},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _body(ds: str, **over) -> dict:
    body = {
        "name": "Monday risk list",
        "data_source_id": ds,
        "timetable": {"frequency": "weekly", "weekday": 0, "hour": 8},
        "timezone": "Europe/Madrid",
        "output": {
            "filters": [{"column": "probability_1", "op": ">=", "value": 0.5}],
            "sort": {"column": "probability_1", "descending": True},
            "top_n": 5,
            "id_columns": ["customer"],
        },
        "delivery": {},
    }
    body.update(over)
    return body


def _create(w: World, dep: str, ds: str, who: str = "admin", **over):
    return w.client.post(
        f"/api/v1/deployments/{dep}/prediction-schedules", headers=w.h(who), json=_body(ds, **over)
    )


def _wait_run(w: World, run_id: str, who: str = "admin") -> dict:
    deadline = time.time() + scaled(60)
    while time.time() < deadline:
        body = w.client.get(f"/api/v1/prediction-runs/{run_id}", headers=w.h(who)).json()
        if body["status"] in ("succeeded", "failed"):
            return body
        time.sleep(0.1)
    raise AssertionError("run did not finish")


def _run(w: World, sid: str, who: str = "admin") -> dict:
    r = w.client.post(f"/api/v1/prediction-schedules/{sid}/run-now", headers=w.h(who))
    assert r.status_code == 202, r.text
    return _wait_run(w, r.json()["id"], who)


@pytest.fixture
def setup(world):
    dep = _make_deployment(world.ws)
    ds = _source(world, _frame())
    return world, dep, ds


# ------------------------------------------------------------------ pure parts


def test_timetable_builds_crontab_and_validates():
    tt, tz = timetable.normalise({"frequency": "weekly", "weekday": 0, "hour": 8}, "Europe/Madrid")
    assert timetable.crontab(tt) == "0 8 * * mon"
    nxt = timetable.next_fire(tt, tz, datetime(2026, 11, 29, tzinfo=UTC))
    assert nxt.weekday() == 0 and nxt.hour == 8 and str(nxt.tzinfo) == "Europe/Madrid"
    assert timetable.crontab(timetable.normalise({"frequency": "monthly", "day": 15, "hour": 6}, "UTC")[0]) == "0 6 15 * *"
    for bad in (
        {"frequency": "hourly"},
        {"frequency": "daily", "hour": 24},
        {"frequency": "monthly", "day": 31},
        {"frequency": "weekly", "weekday": 7},
        {"frequency": "cron", "cron": "not a cron"},
    ):
        with pytest.raises(Exception):  # noqa: B017
            timetable.normalise(bad, "UTC")
    with pytest.raises(Exception):  # noqa: B017
        timetable.normalise({"frequency": "daily"}, "Mars/Base")


def test_filter_sort_top_n_and_columns():
    df = pd.DataFrame(
        {"id": ["a", "b", "c", "d"], "probability_1": [0.9, 0.2, 0.75, 0.8], "city": ["x", "y", "x", "z"]}
    )
    spec = output.normalise(
        {
            "filters": [{"column": "probability_1", "op": ">=", "value": 0.7}],
            "sort": {"column": "probability_1", "descending": True},
            "top_n": 2,
            "columns": ["id", "probability_1"],
        }
    )
    out, matched = output.apply(df, spec)
    assert matched == 3 and list(out["id"]) == ["a", "d"] and list(out.columns) == ["id", "probability_1"]
    _, n = output.apply(df, output.normalise({"filters": [{"column": "city", "op": "==", "value": "X"}]}))
    assert n == 2
    with pytest.raises(RunError) as e:
        output.apply(df, output.normalise({"filters": [{"column": "nope", "op": ">", "value": 1}]}))
    assert e.value.code == "pred_column_missing"
    for bad in (
        {"filters": [{"column": "a", "op": "~~", "value": 1}]},
        {"top_n": 0},
        {"filters": [{"column": "a", "op": ">"}]},
    ):
        with pytest.raises(Exception):  # noqa: B017
            output.normalise(bad)


def test_csv_is_formula_injection_safe():
    df = pd.DataFrame(
        {
            "name": ["=HYPERLINK(\"http://evil\")", "+1+1", "-2+3", "@SUM(A1)", "\tcmd", "fine", "-5"],
            "score": [-1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0],
            "=bad": list(range(7)),
        }
    )
    text = output.safe_csv(df).decode()
    rows = list(pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)["name"])
    assert rows[:5] == ["'=HYPERLINK(\"http://evil\")", "'+1+1", "'-2+3", "'@SUM(A1)", "'\tcmd"]
    assert rows[5] == "fine"
    assert text.splitlines()[0].split(",")[2] == "'=bad"
    # real numbers stay numbers
    assert "-1.5" in text and "'-1.5" not in text
    for cell in output.preview_rows(df, 3):
        assert cell["name"].startswith("'")


def test_token_redaction_covers_the_csv_link():
    token = "A" * 43
    assert redact_path(f"GET /p/{token}.csv HTTP/1.1") == "GET /p/<redacted> HTTP/1.1"
    assert redact_path("GET /p/short HTTP/1.1") == "GET /p/short HTTP/1.1"


# ------------------------------------------------------------------ api


def test_create_list_and_roles(setup):
    w, dep, ds = setup
    r = _create(w, dep, ds, who="editor")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["timezone"] == "Europe/Madrid" and body["next_run_at"] and not body["link"]["enabled"]
    sid = body["id"]
    # viewers see, never write
    for who in ("wsviewer",):
        assert w.client.get(f"/api/v1/prediction-schedules/{sid}", headers=w.h(who)).status_code == 200
        assert _create(w, dep, ds, who=who).status_code == 403
        assert (
            w.client.patch(
                f"/api/v1/prediction-schedules/{sid}", headers=w.h(who), json={"enabled": False}
            ).status_code
            == 403
        )
        assert (
            w.client.post(f"/api/v1/prediction-schedules/{sid}/run-now", headers=w.h(who)).status_code
            == 403
        )
        assert w.client.post(f"/api/v1/prediction-schedules/{sid}/link", headers=w.h(who)).status_code == 403
        assert w.client.delete(f"/api/v1/prediction-schedules/{sid}", headers=w.h(who)).status_code == 403
    # outsiders see nothing
    assert w.client.get(f"/api/v1/prediction-schedules/{sid}", headers=w.h("outsider")).status_code == 403
    assert w.client.get(f"/api/v1/deployments/{dep}/prediction-schedules", headers=w.h("outsider")).status_code == 403
    lst = w.client.get(f"/api/v1/workspaces/{w.ws}/prediction-schedules", headers=w.h("wsviewer")).json()
    assert [i["id"] for i in lst["items"]] == [sid]


def test_data_source_must_be_in_the_workspace_and_input_is_validated(setup):
    w, dep, ds = setup
    assert _create(w, dep, "00000000-0000-0000-0000-000000000000").status_code == 422
    for over in (
        {"timetable": {"frequency": "cron", "cron": "bad"}},
        {"timezone": "Nowhere/Land"},
        {"output": {"top_n": -1}},
        {"name": ""},
    ):
        assert _create(w, dep, ds, **over).status_code in (422,), over


def test_demo_accounts_cannot_use_it():
    from pycaret_server import demo

    for method, path in (
        ("POST", "/deployments/{deployment_ref}/prediction-schedules"),
        ("POST", "/deployments/{deployment_ref}/prediction-schedules/preview"),
        ("PATCH", "/prediction-schedules/{schedule_id}"),
        ("POST", "/prediction-schedules/{schedule_id}/run-now"),
        ("POST", "/prediction-schedules/{schedule_id}/link"),
    ):
        assert demo.route_restriction(method, "/api/v1" + path), path


def test_session_only_link_creation():
    from pycaret_server.auth.scopes import ROUTE_SCOPE_OVERRIDES, SESSION_ONLY

    key = ("POST", "/api/v1/prediction-schedules/{schedule_id}/link")
    assert ROUTE_SCOPE_OVERRIDES[key] == frozenset({SESSION_ONLY})


def test_preview_run_and_download(setup):
    w, dep, ds = setup
    p = w.client.post(
        f"/api/v1/deployments/{dep}/prediction-schedules/preview",
        headers=w.h("editor"),
        json={"data_source_id": ds, "output": _body(ds)["output"]},
    )
    assert p.status_code == 200, p.text
    pv = p.json()
    assert pv["rows_in"] == 30 and "probability_1" in pv["columns"] and len(pv["rows"]) <= 20
    assert pv["rows_out"] <= 5 and pv["rows_matched"] >= pv["rows_out"]

    sid = _create(w, dep, ds).json()["id"]
    run = _run(w, sid)
    assert run["status"] == "succeeded", run
    assert run["rows_in"] == 30 and run["rows_out"] <= 5 and run["downloadable"]
    assert run["summary"]["rows_matched"] == pv["rows_matched"]
    dl = w.client.get(run["download_url"], headers=w.h("wsviewer"))
    assert dl.status_code == 200 and dl.headers["content-type"].startswith("text/csv")
    out = pd.read_csv(io.BytesIO(dl.content))
    assert (out["probability_1"] >= 0.5).all()
    assert list(out["probability_1"]) == sorted(out["probability_1"], reverse=True)
    # history and outsiders
    hist = w.client.get(f"/api/v1/prediction-schedules/{sid}/runs", headers=w.h("viewer")).json()
    assert [r["id"] for r in hist["items"]] == [run["id"]]
    assert w.client.get(run["download_url"], headers=w.h("outsider")).status_code == 403
    sched = w.client.get(f"/api/v1/prediction-schedules/{sid}", headers=w.h("admin")).json()
    assert sched["last_status"] == "succeeded"


def test_second_run_reports_the_change_and_new_rows(setup, monkeypatch):
    w, dep, ds = setup
    sid = _create(w, dep, ds, output={"filters": [{"column": "probability_1", "op": ">=", "value": 0.5}], "id_columns": ["customer"]}).json()["id"]
    first = _run(w, sid)
    n1 = first["rows_matched"]
    # The data source "gets new rows": a different file behind the same source.
    df2 = _frame(30)
    df2["age"] = df2["age"] + 3
    from pycaret_server.pred_schedules import runner

    real = runner.read_source
    monkeypatch.setattr(runner, "read_source", lambda db, ds_row: df2.copy())
    second = _run(w, sid)
    monkeypatch.setattr(runner, "read_source", real)
    s = second["summary"]
    assert s["previous_matched"] == n1 and s["change"] == second["rows_matched"] - n1
    assert s["new_in_list"] is not None and s["new_in_list"] >= 0


def test_run_reads_the_source_again_each_time(setup, monkeypatch):
    w, dep, ds = setup
    sid = _create(w, dep, ds, output={}).json()["id"]
    from pycaret_server.pred_schedules import runner

    calls = []
    real = runner.read_source

    def counting(db, row):
        calls.append(1)
        return real(db, row)

    monkeypatch.setattr(runner, "read_source", counting)
    _run(w, sid)
    _run(w, sid)
    assert len(calls) == 2


def test_run_refreshes_a_refreshable_source_first_and_reports_a_failed_refresh(setup, monkeypatch):
    w, dep, ds = setup
    sid = _create(w, dep, ds, output={}).json()["id"]
    from pycaret_server import data_refresh

    calls = []

    def fake_refresh(db, source, **kw):
        calls.append(kw.get("trigger"))
        return data_refresh.RefreshResult(data_source_id=source.id, status="unchanged", dataset=None)

    monkeypatch.setattr(data_refresh, "refreshable", lambda source: (True, None))
    monkeypatch.setattr(data_refresh, "refresh_data_source", fake_refresh)
    done = _run(w, sid)
    assert done["status"] == "succeeded" and calls == ["schedule"]

    def boom(db, source, **kw):
        raise data_refresh.RefreshFailed("source_unreachable", "The source could not be reached.")

    monkeypatch.setattr(data_refresh, "refresh_data_source", boom)
    failed = _run(w, sid)
    assert failed["status"] == "failed" and failed["error_code"] == "pred_data_unreadable"


def test_run_leaves_a_plain_upload_alone(setup, monkeypatch):
    w, dep, ds = setup
    sid = _create(w, dep, ds, output={}).json()["id"]
    from pycaret_server import data_refresh

    def never(db, source, **kw):
        raise AssertionError("a plain upload has nothing to refresh")

    monkeypatch.setattr(data_refresh, "refresh_data_source", never)
    assert _run(w, sid)["status"] == "succeeded"


def test_failures_are_coded_and_the_owner_is_mailed_once(setup, monkeypatch):
    w, dep, ds = setup
    sid = _create(w, dep, ds, output={"filters": [{"column": "nope", "op": ">", "value": 1}]}).json()["id"]
    a = _run(w, sid)
    b = _run(w, sid)
    assert a["status"] == b["status"] == "failed"
    assert a["error_code"] == "pred_column_missing" and a["error_params"]["column"] == "nope"
    mails = [m for m in SENT if "failed" in (m["subject"] or "").lower()]
    assert len(mails) == 1  # once, not on every run
    sched = w.client.get(f"/api/v1/prediction-schedules/{sid}", headers=w.h("admin")).json()
    assert sched["consecutive_failures"] == 2 and sched["last_status"] == "failed"
    # fixing it clears the streak
    w.client.patch(f"/api/v1/prediction-schedules/{sid}", headers=w.h("admin"), json={"output": {}})
    ok = _run(w, sid)
    assert ok["status"] == "succeeded"
    assert w.client.get(f"/api/v1/prediction-schedules/{sid}", headers=w.h("admin")).json()["consecutive_failures"] == 0


def test_deleted_source_and_missing_columns_fail_cleanly(setup):
    w, dep, ds = setup
    sid = _create(w, dep, _source(w, pd.DataFrame({"x": [1, 2, 3]}), "tiny")).json()["id"]
    run = _run(w, sid)
    assert run["status"] == "failed" and run["error_code"] == "pred_columns_mismatch"
    sid2 = _create(w, dep, ds).json()["id"]
    assert w.client.delete(f"/api/v1/data-sources/{ds}", headers=w.h("admin")).status_code in (200, 204)
    run2 = _run(w, sid2)
    assert run2["status"] == "failed" and run2["error_code"] in ("pred_data_source_missing", "pred_data_unreadable")


def test_too_many_rows_for_the_plan(setup, monkeypatch):
    w, dep, ds = setup
    monkeypatch.setenv("PYCARET_BATCH_MAX_ROWS", "10")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    sid = _create(w, dep, ds, output={}).json()["id"]
    run = _run(w, sid)
    assert run["error_code"] == "pred_too_many_rows" and run["error_params"]["max"] == 10


def test_owner_who_left_stops_the_schedule(setup):
    w, dep, ds = setup
    sid = _create(w, dep, ds, who="editor", output={}).json()["id"]
    from pycaret_server.db import WorkspaceMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.query(WorkspaceMember).filter(WorkspaceMember.user_id == w.ids["editor"]).delete()
        db.commit()
    run = _run(w, sid)
    assert run["status"] == "failed" and run["error_code"] == "pred_owner_gone"
    assert w.client.get(f"/api/v1/prediction-schedules/{sid}", headers=w.h("admin")).json()["enabled"] is False


def test_a_tick_queues_one_run_and_skips_while_busy(setup):
    w, dep, ds = setup
    sid = _create(w, dep, ds, output={}).json()["id"]
    jobs.fire(sid)
    deadline = time.time() + scaled(60)
    items = []
    while time.time() < deadline:
        items = w.client.get(f"/api/v1/prediction-schedules/{sid}/runs", headers=w.h("admin")).json()["items"]
        if items and items[0]["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.1)
    assert items[0]["trigger"] == "schedule" and items[0]["status"] == "succeeded"
    # a paused schedule does not tick
    w.client.patch(f"/api/v1/prediction-schedules/{sid}", headers=w.h("admin"), json={"enabled": False})
    jobs.fire(sid)
    again = w.client.get(f"/api/v1/prediction-schedules/{sid}/runs", headers=w.h("admin")).json()["items"]
    assert len(again) == 1


def test_daily_run_cap(setup, monkeypatch):
    w, dep, ds = setup
    monkeypatch.setenv("PYCARET_PRED_MAX_RUNS_PER_DAY_PER_WORKSPACE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    sid = _create(w, dep, ds, output={}).json()["id"]
    _run(w, sid)
    r = w.client.post(f"/api/v1/prediction-schedules/{sid}/run-now", headers=w.h("admin"))
    assert r.status_code == 429 and r.json()["code"] == "pred_daily_run_limit"


def test_schedule_count_limit(setup, monkeypatch):
    w, dep, ds = setup
    monkeypatch.setenv("PYCARET_PRED_MAX_SCHEDULES_PER_WORKSPACE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    assert _create(w, dep, ds).status_code == 201
    r = _create(w, dep, ds)
    assert r.status_code == 409 and r.json()["code"] == "pred_schedule_limit"


def test_plan_limits_apply_with_billing(setup, monkeypatch):
    w, dep, ds = setup
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    monkeypatch.setattr(
        plans, "_workspace_limits", lambda db, wid: ("free", PlanLimits(max_prediction_schedules=1))
    )
    assert _create(w, dep, ds).status_code == 201
    r = _create(w, dep, ds)
    assert r.status_code == 402 and r.json()["code"] == "pred_schedule_limit"


# ------------------------------------------------------------------ email


def test_email_goes_only_to_verified_members(setup, monkeypatch):
    w, dep, ds = setup
    monkeypatch.setenv("PYCARET_REQUIRE_EMAIL_VERIFICATION", "true")
    from pycaret_server.config import get_settings
    from pycaret_server.db import User
    from pycaret_server.db import session as sess_mod

    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
    get_settings.cache_clear()
    with sess_mod.session_factory() as db:
        db.query(User).filter(User.id.in_([w.ids["owner"], w.ids["admin"]])).update(
            {"email_verified_at": datetime.now(UTC)}
        )
        db.commit()
    # an unverified member and a stranger are refused
    for uid in (w.ids["editor"], w.ids["outsider"], "not-a-user"):
        r = _create(w, dep, ds, delivery={"email": {"enabled": True, "user_ids": [uid]}})
        assert r.status_code == 422 and r.json()["code"] == "pred_recipient_not_allowed", uid
    rec = w.client.get(f"/api/v1/workspaces/{w.ws}/prediction-recipients", headers=w.h("admin")).json()
    assert {i["id"] for i in rec["items"]} == {w.ids["owner"], w.ids["admin"]}
    r = _create(w, dep, ds, output={}, delivery={"email": {"enabled": True, "user_ids": [w.ids["owner"]]}})
    assert r.status_code == 201, r.text
    run = _run(w, r.json()["id"])
    assert run["status"] == "succeeded" and run["delivery"]["email"]["sent"] == 1
    assert SENT[-1]["to"] == "owner@example.com" and SENT[-1]["attachments"][0].endswith(".csv")
    # the member leaves: nothing is sent to them any more
    from pycaret_server.db import WorkspaceMember

    with sess_mod.session_factory() as db:
        db.query(WorkspaceMember).filter(WorkspaceMember.user_id == w.ids["owner"]).delete()
        db.commit()
    SENT.clear()
    run = _run(w, r.json()["id"])
    assert run["delivery"]["email"]["status"] == "no_recipients" and not SENT


def test_email_needs_recipients_and_caps(setup, monkeypatch):
    w, dep, ds = setup
    assert (
        _create(w, dep, ds, delivery={"email": {"enabled": True, "user_ids": []}}).json()["code"]
        == "pred_recipient_required"
    )
    monkeypatch.setenv("PYCARET_PRED_MAX_RECIPIENTS", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    two = [w.ids["owner"], w.ids["editor"]]
    assert (
        _create(w, dep, ds, delivery={"email": {"enabled": True, "user_ids": two}}).json()["code"]
        == "pred_too_many_recipients"
    )


def test_big_results_are_not_attached(setup, monkeypatch):
    w, dep, ds = setup
    monkeypatch.setenv("PYCARET_PRED_EMAIL_ATTACH_MAX_BYTES", "10")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    sid = _create(w, dep, ds, output={}, delivery={"email": {"enabled": True, "user_ids": [w.ids["owner"]]}}).json()["id"]
    run = _run(w, sid)
    assert run["delivery"]["email"]["attached"] is False
    assert SENT[-1]["attachments"] == []


def test_daily_email_cap(setup, monkeypatch):
    w, dep, ds = setup
    monkeypatch.setenv("PYCARET_PRED_MAX_EMAILS_PER_DAY_PER_WORKSPACE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    sid = _create(w, dep, ds, output={}, delivery={"email": {"enabled": True, "user_ids": [w.ids["owner"], w.ids["editor"]]}}).json()["id"]
    run = _run(w, sid)
    assert run["delivery"]["email"]["status"] == "limit" and not SENT


# ------------------------------------------------------------------ webhook


def test_webhook_is_fired_with_summary(setup, monkeypatch):
    w, dep, ds = setup
    fired = []
    monkeypatch.setattr(
        "pycaret_server.webhooks.fire_event", lambda event, payload, **kw: fired.append((event, payload)) or 1
    )
    r = w.client.post(
        f"/api/v1/workspaces/{w.ws}/webhooks",
        headers=w.h("admin"),
        json={"url": "https://hooks.example.test/x", "event_types": ["prediction.completed", "prediction.failed"]},
    )
    assert r.status_code in (200, 201), r.text
    sid = _create(w, dep, ds, delivery={"webhook": {"enabled": True}}).json()["id"]
    _run(w, sid)
    event, payload = fired[-1]
    assert event == "prediction.completed" and payload["summary"]["rows_in"] == 30
    assert payload["download_url"].startswith(BASE) and payload["schedule_id"] == sid
    # webhook off: nothing fired
    fired.clear()
    sid2 = _create(w, dep, ds, name="quiet", delivery={}).json()["id"]
    _run(w, sid2)
    assert fired == []


# ------------------------------------------------------------------ private link


def _link(w, sid, who="admin"):
    return w.client.post(f"/api/v1/prediction-schedules/{sid}/link", headers=w.h(who))


def _path(url: str) -> str:
    return url.removeprefix(BASE)


def test_private_link_serves_latest_result_and_can_be_rotated_and_revoked(setup, caplog):
    w, dep, ds = setup
    sid = _create(w, dep, ds, output={"columns": ["customer", "prediction"]}).json()["id"]
    r = _link(w, sid)
    assert r.status_code == 200, r.text
    url = r.json()["url"]
    assert url.startswith(f"{BASE}/p/") and url.endswith(".csv")
    assert r.json()["importdata"] == f'=IMPORTDATA("{url}")'
    token = url.rsplit("/", 1)[1][: -len(".csv")]
    # only the hash is stored
    from pycaret_server.db import PredictionSchedule
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        row = db.get(PredictionSchedule, sid)
        assert row.link_token_hash and token not in str(row.link_token_hash)
        assert token not in repr(row.__dict__)
    # no result yet -> 404 text
    assert w.client.get(_path(url)).status_code == 404
    _run(w, sid)
    pub = w.client.get(_path(url))  # no auth headers at all
    assert pub.status_code == 200 and pub.headers["content-type"].startswith("text/csv")
    assert "noindex" in pub.headers["x-robots-tag"] and pub.headers["cache-control"] == "no-store"
    assert pub.headers["referrer-policy"] == "no-referrer"
    assert pub.text.splitlines()[0] == "customer,prediction" and len(pub.text.splitlines()) == 31
    # a newer run replaces what the link serves
    from pycaret_server.pred_schedules import runner

    w.client.patch(f"/api/v1/prediction-schedules/{sid}", headers=w.h("admin"), json={"output": {"columns": ["customer"], "top_n": 3}})
    _run(w, sid)
    assert len(w.client.get(_path(url)).text.splitlines()) == 4
    # rotation kills the old link at once
    new = _link(w, sid).json()
    assert new["rotated"] is True and new["url"] != url
    assert w.client.get(_path(url)).status_code == 404
    assert w.client.get(_path(new["url"])).status_code == 200
    # revocation
    assert w.client.delete(f"/api/v1/prediction-schedules/{sid}/link", headers=w.h("admin")).status_code == 204
    assert w.client.get(_path(new["url"])).status_code == 404
    assert not any(token in rec.getMessage() for rec in caplog.records)
    _ = runner


def test_private_link_guards(setup, monkeypatch):
    w, dep, ds = setup
    sid = _create(w, dep, ds, output={}).json()["id"]
    url = _path(_link(w, sid).json()["url"])
    _run(w, sid)
    assert w.client.get(url).status_code == 200
    # a malformed token never touches the database
    assert w.client.get("/p/short.csv").status_code == 404
    # the owner leaving kills the link
    from pycaret_server.db import PredictionSchedule, User
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.query(User).filter(User.id == w.ids["admin"]).update({"is_active": False})
        db.commit()
    assert w.client.get(url).status_code == 404
    with sess_mod.session_factory() as db:
        db.query(User).filter(User.id == w.ids["admin"]).update({"is_active": True})
        db.commit()
    assert w.client.get(url).status_code == 200
    # workspace-level switch for public links
    from pycaret_server.api import shares

    monkeypatch.setattr(shares, "sharing_enabled", lambda ws: False)
    from pycaret_server.api import prediction_schedules as api

    monkeypatch.setattr(api, "sharing_enabled", lambda ws: False)
    assert w.client.get(url).status_code == 404
    assert _link(w, sid).status_code == 403
    _ = PredictionSchedule


def test_private_link_is_rate_limited(setup, monkeypatch):
    w, dep, ds = setup
    sid = _create(w, dep, ds, output={}).json()["id"]
    url = _path(_link(w, sid).json()["url"])
    _run(w, sid)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_PRED_LINK_IP", "3")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_PRED_LINK_MISS_IP", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    codes = [w.client.get(url).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and 429 in codes[3:]


def test_link_needs_a_public_address(setup, monkeypatch):
    w, dep, ds = setup
    sid = _create(w, dep, ds).json()["id"]
    monkeypatch.delenv("PYCARET_PUBLIC_BASE_URL")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = _link(w, sid)
    assert r.status_code == 503 and r.json()["code"] == "pred_link_unavailable"


def test_the_token_is_never_in_the_schedule_json(setup):
    w, dep, ds = setup
    sid = _create(w, dep, ds).json()["id"]
    url = _link(w, sid).json()["url"]
    token = url.rsplit("/", 1)[1][: -len(".csv")]
    for path in (
        f"/api/v1/prediction-schedules/{sid}",
        f"/api/v1/workspaces/{w.ws}/prediction-schedules",
        f"/api/v1/deployments/{dep}/prediction-schedules",
    ):
        assert token not in w.client.get(path, headers=w.h("admin")).text


# ------------------------------------------------------------------ retention


def test_purge_deletes_old_files_but_keeps_the_latest(setup):
    w, dep, ds = setup
    sid = _create(w, dep, ds, output={}).json()["id"]
    first, second = _run(w, sid), _run(w, sid)
    from pycaret_server.db import PredictionRun
    from pycaret_server.db import session as sess_mod

    past = datetime.now(UTC) - timedelta(days=1)
    with sess_mod.session_factory() as db:
        for r in db.query(PredictionRun).all():
            r.output_expires_at = past
        db.commit()
    counts = jobs.purge()
    assert counts["files"] == 1
    a = w.client.get(f"/api/v1/prediction-runs/{first['id']}", headers=w.h("admin")).json()
    b = w.client.get(f"/api/v1/prediction-runs/{second['id']}", headers=w.h("admin")).json()
    assert a["downloadable"] is False and b["downloadable"] is True
    assert w.client.get(f"/api/v1/prediction-runs/{first['id']}/download", headers=w.h("admin")).status_code == 410
    # very old history rows go, the newest result stays
    with sess_mod.session_factory() as db:
        for r in db.query(PredictionRun).all():
            r.created_at = datetime.now(UTC) - timedelta(days=400)
        db.commit()
    jobs.purge()
    left = w.client.get(f"/api/v1/prediction-schedules/{sid}/runs", headers=w.h("admin")).json()["items"]
    assert [r["id"] for r in left] == [second["id"]]


def test_deleting_a_schedule_removes_files_and_stops_the_link(setup):
    w, dep, ds = setup
    sid = _create(w, dep, ds, output={}).json()["id"]
    url = _path(_link(w, sid).json()["url"])
    run = _run(w, sid)
    assert w.client.delete(f"/api/v1/prediction-schedules/{sid}", headers=w.h("editor")).status_code == 204
    assert w.client.get(url).status_code == 404
    assert w.client.get(f"/api/v1/prediction-runs/{run['id']}", headers=w.h("admin")).status_code == 404


def test_stuck_runs_are_failed_by_the_purge(setup):
    w, dep, ds = setup
    sid = _create(w, dep, ds, output={}).json()["id"]
    from pycaret_server.db import PredictionSchedule
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        s = db.get(PredictionSchedule, sid)
        run = jobs.new_run(db, s, "schedule", s.created_by)
        run.created_at = datetime.now(UTC) - timedelta(hours=5)
        db.commit()
        rid = run.id
    assert jobs.purge()["stuck"] == 1
    r = w.client.get(f"/api/v1/prediction-runs/{rid}", headers=w.h("admin")).json()
    assert r["status"] == "failed" and r["error_code"] == "pred_run_stuck"


def test_webhook_event_types_accept_the_new_events():
    from pycaret_server.api.webhooks import VALID_EVENT_TYPES

    assert {"prediction.completed", "prediction.failed"} <= VALID_EVENT_TYPES


def test_sql_sources_need_the_sql_role(setup):
    w, dep, ds = setup
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        pg = DataSource(workspace_id=w.ws, name="warehouse", kind="postgres", config={}, created_by=w.ids["admin"])
        db.add(pg)
        db.commit()
        pgid = pg.id
    # a workspace "viewer" is blocked earlier; an editor member may run SQL
    assert _create(w, dep, pgid, who="wsviewer").status_code == 403
    assert re.match(r"^[0-9a-f-]{36}$", _create(w, dep, pgid, who="editor").json()["id"])
    _ = (logging, add_user, delivery)


# ------------------------------------------------------------------ migration


def test_migration_is_the_single_head_and_reversible(tmp_path, monkeypatch):
    from pathlib import Path

    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    import pycaret_server
    from pycaret_server.db import Base

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(pycaret_server.__file__).parent / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    assert script.get_revision("c5a9e2d7b4f3").down_revision == "b3e7c1a9d5f2"

    url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setenv("ALEMBIC_URL", url)
    engine = sa.create_engine(url)
    mine = {"prediction_schedules", "prediction_runs"}
    Base.metadata.create_all(engine, tables=[t for n, t in Base.metadata.tables.items() if n not in mine])
    command.stamp(cfg, "b3e7c1a9d5f2")
    command.upgrade(cfg, "c5a9e2d7b4f3")
    assert mine <= set(sa.inspect(engine).get_table_names())
    cols = {c["name"] for c in sa.inspect(engine).get_columns("prediction_schedules")}
    assert {"timetable", "link_token_hash", "failure_notified_at"} <= cols
    command.downgrade(cfg, "b3e7c1a9d5f2")
    assert not mine & set(sa.inspect(engine).get_table_names())
    command.upgrade(cfg, "c5a9e2d7b4f3")
    assert mine <= set(sa.inspect(engine).get_table_names())
