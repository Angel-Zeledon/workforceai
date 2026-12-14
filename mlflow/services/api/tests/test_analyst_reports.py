"""Scheduled reports and threshold alerts: sources, timetable, alerts, mail, webhook, limits, roles."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime, timedelta

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401
from test_metrics import NET, ORDERS

from pycaret_server.analyst_reports import alerts, jobs, render, sources, timing
from pycaret_server.analyst_reports.sources import ReportContent, SourceKind
from pycaret_server.errors import ApiError

BASE = "https://app.example.test"
SENT: list[dict] = []
API = "/api/v1"
# Net sales of the paid orders in ORDERS: 100 + 200 + 100 + 150 + 100 + 200.
NET_TOTAL = 850.0


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
    monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("PYCARET_SMTP_FROM", "noreply@example.test")
    monkeypatch.setenv("PYCARET_REQUIRE_EMAIL_VERIFICATION", "false")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_REPORT_SEND_USER", "1000")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    SENT.clear()

    def fake_deliver(msg):
        atts = [(p.get_filename(), p.get_content()) for p in msg.iter_attachments()]
        body = msg.get_body(preferencelist=("plain",))
        html_part = msg.get_body(preferencelist=("html",))
        SENT.append(
            {
                "to": msg["To"],
                "subject": msg["Subject"],
                "attachments": atts,
                "text": body.get_content() if body else "",
                "html": html_part.get_content() if html_part else "",
            }
        )

    monkeypatch.setattr("pycaret_server.mailer.deliver", fake_deliver)
    yield
    get_settings.cache_clear()


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _orders(w: World, name: str = "orders") -> str:
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/data-sources/upload",
        headers=w.h("admin"),
        data={"name": name},
        files={"file": ("orders.csv", io.BytesIO(ORDERS.encode()), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _metric(w: World, ds: str, approve: bool = True) -> dict:
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/metric-definitions",
        headers=w.h("admin"),
        json={"data_source_id": ds, "spec": NET},
    )
    assert r.status_code in (200, 201), r.text
    m = r.json()
    if approve:
        a = w.client.post(f"{API}/metric-definitions/{m['id']}/approve", headers=w.h("admin"))
        assert a.status_code == 200, a.text
        m = a.json()
    return m


def _body(ds: str, slug: str, **over) -> dict:
    body = {
        "name": "Monday net sales",
        "source": {"kind": "metric", "data_source_id": ds, "metric": slug},
        "timetable": {"frequency": "weekly", "weekday": 0, "hour": 8},
        "timezone": "Europe/Madrid",
        "language": "en",
        "delivery": {"email": {"enabled": True, "user_ids": []}, "webhook": {"enabled": False}},
    }
    body.update(over)
    return body


def _mail_to(w: World, *who: str) -> dict:
    return {"email": {"enabled": True, "user_ids": [w.ids[x] for x in who]}, "webhook": {"enabled": False}}


def _create(w: World, body: dict, who: str = "admin"):
    return w.client.post(f"{API}/workspaces/{w.ws}/report-schedules", headers=w.h(who), json=body)


def _setup(w: World, **over):
    ds = _orders(w)
    m = _metric(w, ds)
    over.setdefault("delivery", _mail_to(w, "editor", "wsadmin"))
    r = _create(w, _body(ds, m["slug"], **over))
    assert r.status_code == 201, r.text
    return ds, m, r.json()


def _runs(w: World, sid: str, who: str = "admin") -> list[dict]:
    r = w.client.get(f"{API}/report-schedules/{sid}/runs", headers=w.h(who))
    assert r.status_code == 200, r.text
    return r.json()["items"]


def _set_state(sid: str, **state) -> None:
    from pycaret_server.db import ReportSchedule
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        row = db.get(ReportSchedule, sid)
        row.state = {**(row.state or {}), **state}
        db.commit()


# ------------------------------------------------------------------ pure parts


def test_interval_and_calendar_timetables():
    tt, tz = timing.normalise({"frequency": "interval", "every_minutes": 90}, "Europe/Madrid")
    assert tt == {"frequency": "interval", "every_minutes": 90} and tz == "Europe/Madrid"
    assert timing.shortest_gap_seconds(tt) == 90 * 60
    nxt = timing.next_fire(tt, tz, datetime(2026, 12, 1, tzinfo=UTC))
    assert nxt is not None and nxt.utcoffset() is not None
    daily, _ = timing.normalise({"frequency": "daily", "hour": 7}, "UTC")
    assert timing.shortest_gap_seconds(daily) == 24 * 3600
    cron, _ = timing.normalise({"frequency": "cron", "cron": "*/30 * * * *"}, "UTC")
    assert timing.shortest_gap_seconds(cron) == 30 * 60
    for bad in (
        {"frequency": "interval", "every_minutes": 1},
        {"frequency": "interval", "every_minutes": True},
        {"frequency": "interval", "every_minutes": 10**6},
        {"frequency": "interval"},
        {"frequency": "hourly"},
    ):
        with pytest.raises(ApiError):
            timing.normalise(bad, "UTC")
    with pytest.raises(ApiError):
        timing.normalise({"frequency": "interval", "every_minutes": 60}, "Mars/Base")


def test_alert_conditions_validate_and_compare():
    c = alerts.normalise({"op": "gt", "value": 100})
    assert c == {"op": "gt", "value": 100.0, "cooldown_minutes": 60}
    for bad in (
        None,
        {"op": "between", "value": 1},
        {"op": "gt", "value": "x"},
        {"op": "gt", "value": True},
        {"op": "gt", "value": float("inf")},
        {"op": "rises_pct", "value": 0},
        {"op": "gt", "value": 1, "cooldown_minutes": -1},
    ):
        with pytest.raises(ApiError):
            alerts.normalise(bad)
    cond = lambda op, v: {"op": op, "value": v, "cooldown_minutes": 0}  # noqa: E731
    assert alerts.breached(cond("gt", 10), 11, None) is True
    assert alerts.breached(cond("gt", 10), 10, None) is False
    assert alerts.breached(cond("gte", 10), 10, None) is True
    assert alerts.breached(cond("lt", 10), 9, None) is True
    assert alerts.breached(cond("lte", 10), 10, None) is True
    assert alerts.breached(cond("rises_pct", 20), 130, 100) is True
    assert alerts.breached(cond("rises_pct", 20), 110, 100) is False
    assert alerts.breached(cond("falls_pct", 20), 70, 100) is True
    assert alerts.breached(cond("falls_pct", 20), 90, 100) is False
    # No value, no baseline or a zero baseline: cannot be decided (never a false alarm).
    assert alerts.breached(cond("gt", 1), None, None) is None
    assert alerts.breached(cond("rises_pct", 1), 5, None) is None
    assert alerts.breached(cond("rises_pct", 1), 5, 0) is None
    assert alerts.change_pct(150, -100) == pytest.approx(250.0)


def test_alert_fires_once_per_breach_with_cooldown():
    cond = {"op": "gt", "value": 100.0, "cooldown_minutes": 60}
    t0 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    fire, st, why = alerts.decide(cond, {}, 150, None, now=t0)
    assert (fire, why, st["breached"]) == (True, "fired", True)
    # Still above: quiet.
    fire, st, why = alerts.decide(cond, st, 160, 150, now=t0 + timedelta(minutes=10))
    assert (fire, why) == (False, "still_breached")
    # Back under: the breach ends.
    fire, st, why = alerts.decide(cond, st, 50, 160, now=t0 + timedelta(minutes=20))
    assert (fire, why, st["breached"]) == (False, "ok", False)
    # Above again inside the cooldown: held back, and it stays armed ...
    fire, st, why = alerts.decide(cond, st, 170, 50, now=t0 + timedelta(minutes=30))
    assert (fire, why, st["breached"]) == (False, "cooldown", False)
    # ... so it fires as soon as the cooldown is over and the value is still high.
    fire, st, why = alerts.decide(cond, st, 170, 170, now=t0 + timedelta(minutes=61))
    assert (fire, why) == (True, "fired")
    # Cannot be evaluated: state untouched.
    fire, st2, why = alerts.decide(cond, st, None, 170, now=t0 + timedelta(hours=5))
    assert (fire, why, st2) == (False, "not_evaluable", st)


def test_numbers_are_formatted_per_language_and_csv_is_formula_safe():
    assert render.fmt_number(1234567.5, "en") == "1,234,567.50"
    assert render.fmt_number(1234567.5, "es") == "1.234.567,50"
    assert render.fmt_number(850, "en", "money", "EUR") == "850 EUR"
    assert render.fmt_number(12.5, "es", "percent") == "12,50 %"
    c = ReportContent(title="t", columns=["name", "total"], rows=[["=HYPERLINK(\"x\")", 1], ["@sum", 2], ["ok", 3]])
    csv = render.csv_bytes(c).decode()
    lines = csv.strip().split("\n")
    assert lines[0] == "name,total"
    assert lines[1].startswith("\"'=") and lines[2].startswith("'@") and lines[3] == "ok,3"


def test_mail_escapes_cells_and_trims_rows():
    c = ReportContent(
        title="Net sales",
        columns=["region", "Net sales"],
        rows=[["<script>alert(1)</script>", 10.5]] + [[f"r{i}", float(i)] for i in range(40)],
        value=None,
        definition="Net sales v1",
    )
    subject, text, page = render.build_message(
        name="Weekly", workspace_id="w1", content=c, lang="en", alert_text=None,
        csv=b"a,b\n", attached=True, max_rows=5,
    )
    assert subject == "Weekly"
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert page.count("<tr>") == 6 and "36 more rows are in the attached CSV." in page  # header row + 5 data rows
    assert "Definition: Net sales v1" in text
    _s, t_es, _p = render.build_message(
        name="Semanal", workspace_id="w1", content=c, lang="es", alert_text="Alerta x",
        csv=None, attached=False, max_rows=5,
    )
    assert "filas más no se muestran" in t_es and _s == "Alerta: Semanal"


# ----------------------------------------------------------------------- API


def test_create_lists_and_describes_a_metric_report(world):
    ds, m, r = _setup(world)
    assert r["mode"] == "report" and r["enabled"] and r["source_info"]["metric"] == m["slug"]
    assert r["next_run_at"] and r["last_run"] is None and r["source_info"]["data_source_name"] == "orders"
    lst = world.client.get(f"{API}/workspaces/{world.ws}/report-schedules", headers=world.h("wsviewer")).json()
    assert [i["id"] for i in lst["items"]] == [r["id"]]
    assert lst["limits"]["kinds"] == ["dashboard", "deployment_kpi", "metric", "query_plan", "saved_query"]  # INT22b: + saved_query, dashboard, deployment_kpi
    assert world.client.get(f"{API}/report-schedules/{r['id']}", headers=world.h("outsider")).status_code == 403


def test_send_now_mails_each_member_with_csv_and_records_history(world):
    ds, m, r = _setup(world)
    assert SENT == []  # saving does not mail
    res = world.client.post(f"{API}/report-schedules/{r['id']}/send-now", headers=world.h("editor"))
    assert res.status_code == 200, res.text
    run = res.json()
    assert run["status"] == "succeeded" and run["trigger"] == "manual" and run["rows"] == 1
    assert run["value"] == pytest.approx(NET_TOTAL)
    assert sorted(run["delivered_to"]["email"]) == ["editor@example.com", "wsadmin@example.com"]
    assert sorted(x["to"] for x in SENT) == ["editor@example.com", "wsadmin@example.com"]
    one = SENT[0]
    assert one["subject"] == "Monday net sales"
    name, content = one["attachments"][0]
    assert name.startswith("Monday-net-sales-") and name.endswith(".csv")
    assert "Net sales" in content and "850" in content
    assert "850" in one["text"] and f"{BASE}/workspaces/{world.ws}/settings/reports" in one["text"]
    assert "<table" in one["html"] and "Net sales v1" in one["html"]
    hist = _runs(world, r["id"])
    assert len(hist) == 1 and hist[0]["id"] == run["id"]
    got = world.client.get(f"{API}/report-schedules/{r['id']}", headers=world.h("admin")).json()
    assert got["last_status"] == "succeeded" and got["last_run"]["id"] == run["id"]
    # A viewer reads the history but cannot send.
    assert _runs(world, r["id"], "wsviewer")
    assert world.client.post(f"{API}/report-schedules/{r['id']}/send-now", headers=world.h("wsviewer")).status_code == 403


def test_spanish_report_is_mailed_in_spanish(world):
    ds, m, r = _setup(world, language="es")
    world.client.post(f"{API}/report-schedules/{r['id']}/send-now", headers=world.h("admin"))
    assert "Generado" in SENT[0]["text"] and "Definición: Net sales v1" in SENT[0]["text"]
    assert "850" in SENT[0]["text"]


def test_grouped_metric_and_the_csv_carry_every_group(world):
    ds = _orders(world)
    m = _metric(world, ds)
    src = {"kind": "metric", "data_source_id": ds, "metric": m["slug"], "group_by": [{"column": "region"}]}
    r = _create(world, _body(ds, m["slug"], source=src, delivery=_mail_to(world, "editor")))
    assert r.status_code == 201, r.text
    run = world.client.post(f"{API}/report-schedules/{r.json()['id']}/send-now", headers=world.h("admin")).json()
    assert run["status"] == "succeeded" and run["rows"] == 2 and run["value"] is None
    csv = SENT[0]["attachments"][0][1]
    assert "north" in csv and "south" in csv


def test_query_plan_source_from_a_plan_and_from_a_saved_question(world):
    from pycaret_server.db import DataChatTurn
    from pycaret_server.db import session as sess_mod

    ds = _orders(world)
    plan = {
        "filters": [{"column": "status", "op": "eq", "value": "paid"}],
        "aggregations": [{"fn": "sum", "column": "total_price", "as": "revenue"}],
    }
    r = _create(
        world,
        _body(
            ds, "x", source={"kind": "query_plan", "data_source_id": ds, "plan": plan}, name="Paid revenue",
            delivery=_mail_to(world, "editor"),
        ),
    )
    assert r.status_code == 201, r.text
    run = world.client.post(f"{API}/report-schedules/{r.json()['id']}/send-now", headers=world.h("admin")).json()
    assert run["status"] == "succeeded" and run["value"] == pytest.approx(1028.5)
    # The same plan taken from the user's question history.
    with sess_mod.session_factory() as db:
        turn = DataChatTurn(
            workspace_id=world.ws, data_source_id=ds, user_id=world.ids["admin"], source="builder", plan=plan
        )
        db.add(turn)
        db.commit()
        turn_id = turn.id
    r2 = _create(world, _body(ds, "x", source={"kind": "query_plan", "turn_id": turn_id}, name="From history", delivery=_mail_to(world, "editor")),
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["source"]["plan"]["aggregations"][0]["as"] == "revenue"
    # Someone else's question is not available.
    r3 = _create(world, _body(ds, "x", source={"kind": "query_plan", "turn_id": turn_id}), who="wsadmin")
    assert r3.status_code == 422 and r3.json()["code"] == "report_turn_missing"


def test_a_plan_that_does_not_fit_the_data_is_refused(world):
    ds = _orders(world)
    bad = {"aggregations": [{"fn": "sum", "column": "nope"}]}
    r = _create(world, _body(ds, "x", source={"kind": "query_plan", "data_source_id": ds, "plan": bad}))
    assert r.status_code == 422 and r.json()["code"].startswith("ask_plan")


def test_only_approved_metrics_can_be_reported(world):
    ds = _orders(world)
    m = _metric(world, ds, approve=False)
    r = _create(world, _body(ds, m["slug"]))
    assert r.status_code == 422 and r.json()["code"] == "report_metric_unavailable"
    r = _create(world, _body(ds, "nope"))
    assert r.json()["code"] == "report_metric_unavailable"
    r = _create(world, _body(ds, "x", source={"kind": "dashboard", "id": "1"}))
    assert r.status_code == 422 and r.json()["code"] == "report_source_invalid"
    r = _create(world, _body(ds, "x", source="nope"))
    assert r.status_code == 422 and r.json()["code"] == "field_invalid"  # not an object: schema validation


def test_validation_errors_are_coded(world):
    ds = _orders(world)
    m = _metric(world, ds)
    slug = m["slug"]
    cases = [
        ({"timetable": {"frequency": "interval", "every_minutes": 1}}, "report_timetable_invalid"),
        ({"timezone": "Mars/Base"}, "pred_timezone_unknown"),
        ({"mode": "alert"}, "report_alert_required"),
        ({"alert": {"op": "wat", "value": 1}}, "report_alert_invalid"),
        ({"delivery": {}}, "report_no_delivery"),
        ({"delivery": {"email": {"enabled": True, "user_ids": []}}}, "report_recipient_required"),
        ({"delivery": {"email": {"enabled": True, "user_ids": ["nobody"]}}}, "report_recipient_not_allowed"),
        ({"delivery": "x"}, "field_invalid"),  # not an object: schema validation
        (
            {
                "source": {"kind": "metric", "data_source_id": ds, "metric": slug, "group_by": [{"column": "region"}]},
                "alert": {"op": "gt", "value": 1},
            },
            "report_alert_needs_value",
        ),
        ({"source": {"kind": "metric", "data_source_id": "nope", "metric": slug}}, "report_data_source_missing"),
    ]
    for over, code in cases:
        body = _body(ds, slug, delivery=_mail_to(world, "editor"))
        body.update(over)
        r = _create(world, body)
        assert r.status_code == 422 and r.json()["code"] == code, (over, r.text)
    assert world.client.get(f"{API}/workspaces/{world.ws}/report-schedules", headers=world.h("admin")).json()["items"] == []


def test_outsiders_viewers_and_non_members_cannot_get_mail(world):
    ds = _orders(world)
    m = _metric(world, ds)
    body = _body(ds, m["slug"], delivery=_mail_to(world, "editor"))
    assert _create(world, body, "wsviewer").status_code == 403
    assert _create(world, body, "outsider").status_code == 403
    body["delivery"] = {"email": {"enabled": True, "user_ids": [world.ids["outsider"]]}}
    assert _create(world, body).json()["code"] == "report_recipient_not_allowed"


def test_edit_pause_resume_delete(world):
    ds, m, r = _setup(world)
    sid = r["id"]
    assert world.client.patch(f"{API}/report-schedules/{sid}", headers=world.h("wsviewer"), json={"name": "x"}).status_code == 403
    p = world.client.patch(
        f"{API}/report-schedules/{sid}",
        headers=world.h("editor"),
        json={"name": "Renamed", "timetable": {"frequency": "interval", "every_minutes": 120}, "language": "es"},
    )
    assert p.status_code == 200, p.text
    assert p.json()["name"] == "Renamed" and p.json()["timetable"]["every_minutes"] == 120
    assert p.json()["created_by"] == world.ids["editor"]  # runs act as the last editor
    from pycaret_server.scheduler import get_scheduler

    assert get_scheduler().get_job(jobs.SCHEDULER_PREFIX + sid) is not None
    paused = world.client.post(f"{API}/report-schedules/{sid}/pause", headers=world.h("admin")).json()
    assert paused["enabled"] is False and paused["next_run_at"] is None
    assert get_scheduler().get_job(jobs.SCHEDULER_PREFIX + sid) is None
    back = world.client.post(f"{API}/report-schedules/{sid}/resume", headers=world.h("admin")).json()
    assert back["enabled"] is True and back["next_run_at"]
    assert get_scheduler().get_job(jobs.SCHEDULER_PREFIX + sid) is not None
    assert world.client.delete(f"{API}/report-schedules/{sid}", headers=world.h("wsviewer")).status_code == 403
    assert world.client.delete(f"{API}/report-schedules/{sid}", headers=world.h("editor")).status_code == 204
    assert world.client.get(f"{API}/report-schedules/{sid}", headers=world.h("admin")).json()["code"] == "report_not_found"
    assert get_scheduler().get_job(jobs.SCHEDULER_PREFIX + sid) is None


def test_preview_renders_without_sending_or_saving(world):
    ds = _orders(world)
    m = _metric(world, ds)
    src = {"kind": "metric", "data_source_id": ds, "metric": m["slug"]}
    r = world.client.post(
        f"{API}/workspaces/{world.ws}/report-schedules/preview",
        headers=world.h("editor"),
        json={"source": src, "alert": {"op": "gt", "value": 800}},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["value"] == pytest.approx(NET_TOTAL) and body["alert_breached_now"] is True
    assert body["definition"] == "Net sales v1" and body["unit"] == "money"
    assert SENT == []
    assert world.client.get(f"{API}/workspaces/{world.ws}/report-schedules", headers=world.h("admin")).json()["items"] == []
    assert (
        world.client.post(f"{API}/workspaces/{world.ws}/report-schedules/preview", headers=world.h("wsviewer"), json={"source": src}).status_code
        == 403
    )


# -------------------------------------------------------------------- alerts


def test_alert_mode_mails_only_on_a_breach_and_only_once(world):
    ds = _orders(world)
    m = _metric(world, ds)
    quiet = _create(
        world,
        _body(ds, m["slug"], name="Quiet", mode="alert", alert={"op": "gt", "value": 5000}, delivery=_mail_to(world, "editor")),
    ).json()
    loud = _create(
        world,
        _body(ds, m["slug"], name="Loud", mode="alert", alert={"op": "gt", "value": 800, "cooldown_minutes": 0}, delivery=_mail_to(world, "editor")),
    ).json()
    jobs.fire(quiet["id"])
    assert SENT == []
    q = _runs(world, quiet["id"])[0]
    assert q["status"] == "succeeded" and q["alert_fired"] is False and q["delivered_to"] == {"email": [], "webhook": 0}
    jobs.fire(loud["id"])
    assert len(SENT) == 1 and SENT[0]["subject"] == "Alert: Loud"
    assert "above 800" in SENT[0]["text"] and "Alert: Loud" in SENT[0]["html"]
    assert _runs(world, loud["id"])[0]["alert_fired"] is True
    jobs.fire(loud["id"])  # still above: quiet
    assert len(SENT) == 1
    state = world.client.get(f"{API}/report-schedules/{loud['id']}", headers=world.h("admin")).json()["alert_state"]
    assert state["breached"] is True and state["last_value"] == pytest.approx(NET_TOTAL)
    # A new threshold resets the breach state: 850 is under 900, so nothing is sent.
    world.client.patch(f"{API}/report-schedules/{loud['id']}", headers=world.h("admin"), json={"alert": {"op": "gt", "value": 900}})
    jobs.fire(loud["id"])
    assert len(SENT) == 1
    # And a threshold under the value fires again (a new breach).
    world.client.patch(f"{API}/report-schedules/{loud['id']}", headers=world.h("admin"), json={"alert": {"op": "gt", "value": 700, "cooldown_minutes": 0}})
    jobs.fire(loud["id"])
    assert len(SENT) == 2


def test_percent_change_alert_compares_with_the_previous_run(world):
    ds = _orders(world)
    m = _metric(world, ds)
    s = _create(
        world,
        _body(ds, m["slug"], mode="alert", alert={"op": "rises_pct", "value": 20}, delivery=_mail_to(world, "editor")),
    ).json()
    jobs.fire(s["id"])  # first run: no baseline, nothing to compare, but the value is remembered
    assert SENT == []
    first = _runs(world, s["id"])[0]
    assert first["previous_value"] is None and first["value"] == pytest.approx(NET_TOTAL)
    _set_state(s["id"], last_value=400.0, breached=False)  # 850 is +112 % over 400
    jobs.fire(s["id"])
    assert len(SENT) == 1 and "up 112.50% from the previous run" in SENT[0]["text"]
    last = _runs(world, s["id"])[0]
    assert last["alert_fired"] is True and last["previous_value"] == pytest.approx(400.0)


def test_send_now_in_alert_mode_always_sends_and_never_moves_the_breach_state(world):
    ds = _orders(world)
    m = _metric(world, ds)
    s = _create(
        world,
        _body(ds, m["slug"], mode="alert", alert={"op": "gt", "value": 800}, delivery=_mail_to(world, "editor")),
    ).json()
    r = world.client.post(f"{API}/report-schedules/{s['id']}/send-now", headers=world.h("admin")).json()
    assert r["status"] == "succeeded" and r["alert_fired"] is False
    assert len(SENT) == 1 and "above 800" in SENT[0]["text"]  # the banner shows the condition holds
    st = world.client.get(f"{API}/report-schedules/{s['id']}", headers=world.h("admin")).json()["alert_state"]
    assert st["breached"] is False and st["last_value"] is None
    jobs.fire(s["id"])  # the real alert still fires on the schedule
    assert len(SENT) == 2


# ------------------------------------------------------------------- webhook


def _subscribe(world, events) -> list[dict]:
    from pycaret_server.db import WebhookSubscription
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.add(
            WebhookSubscription(
                workspace_id=world.ws, url="https://hooks.example.test/in", event_types=events,
                secret_encrypted="s3cret", enabled=True,
            )
        )
        db.commit()
    return []


def test_webhook_event_is_signed_and_carries_the_numbers(world, monkeypatch):
    import hashlib
    import hmac

    import httpx

    from pycaret_server import webhooks

    posts: list[tuple[str, bytes, dict]] = []

    def fake_post(url, body, headers):
        posts.append((url, body, headers))
        return httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", fake_post)
    _subscribe(world, ["report.delivered", "report.alert"])
    ds, m, r = _setup(world, delivery={"email": {"enabled": False, "user_ids": []}, "webhook": {"enabled": True}})
    run = world.client.post(f"{API}/report-schedules/{r['id']}/send-now", headers=world.h("admin")).json()
    assert run["status"] == "succeeded" and run["delivered_to"] == {"email": [], "webhook": 1}
    assert SENT == []
    url, body, headers = posts[0]
    assert url == "https://hooks.example.test/in" and headers["X-Mlflow-Event"] == "report.delivered"
    assert headers["X-Mlflow-Signature"] == hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    data = json.loads(body)["data"]
    assert data["schedule_id"] == r["id"] and data["value"] == pytest.approx(NET_TOTAL)
    assert data["columns"] == ["Net sales"] and data["row_count"] == 1 and data["workspace_id"] == world.ws


def test_report_events_are_valid_webhook_event_types():
    from pycaret_server.api.webhooks import VALID_EVENT_TYPES

    assert {"report.delivered", "report.alert", "report.failed"} <= VALID_EVENT_TYPES


def test_failed_run_fires_the_failed_event(world, monkeypatch):
    import httpx

    from pycaret_server import webhooks

    posts = []
    monkeypatch.setattr(webhooks, "_post", lambda url, body, headers: posts.append(headers) or httpx.Response(200))
    _subscribe(world, ["report.failed"])
    ds, m, r = _setup(world, delivery={"email": {"enabled": False, "user_ids": []}, "webhook": {"enabled": True}})
    _delete_source(ds)
    jobs.fire(r["id"])
    assert [h["X-Mlflow-Event"] for h in posts] == ["report.failed"]


# ------------------------------------------------------------------- failures


def _delete_source(ds: str) -> None:
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.delete(db.get(DataSource, ds))
        db.commit()


def test_deleted_source_pauses_the_report_and_mails_the_owner_once(world):
    ds, m, r = _setup(world)
    _delete_source(ds)
    jobs.fire(r["id"])
    got = world.client.get(f"{API}/report-schedules/{r['id']}", headers=world.h("admin")).json()
    assert got["enabled"] is False and got["last_status"] == "failed"
    run = _runs(world, r["id"])[0]
    assert run["status"] == "failed" and run["error_code"] in ("report_source_gone", "report_data_source_missing")
    assert [x["to"] for x in SENT] == ["admin@example.com"]
    assert "failed" in SENT[0]["subject"].lower()
    jobs.fire(r["id"])  # paused: no tick, no second mail
    assert len(SENT) == 1


def test_unapproved_metric_pauses_the_report(world):
    ds, m, r = _setup(world)
    from pycaret_server.db import MetricDefinition
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(MetricDefinition, m["id"]).archived_at = datetime.now(UTC)
        db.commit()
    jobs.fire(r["id"])
    run = _runs(world, r["id"])[0]
    assert run["status"] == "failed" and run["error_code"] == "report_metric_unavailable"
    assert run["error_params"]["slug"] == m["slug"]
    assert world.client.get(f"{API}/report-schedules/{r['id']}", headers=world.h("admin")).json()["enabled"] is False


def test_owner_who_left_pauses_the_report(world):
    from sqlalchemy import delete

    from pycaret_server.db import WorkspaceMember
    from pycaret_server.db import session as sess_mod

    ds = _orders(world)
    m = _metric(world, ds)
    r = _create(world, _body(ds, m["slug"], delivery=_mail_to(world, "wsadmin")), "editor").json()
    with sess_mod.session_factory() as db:
        db.execute(delete(WorkspaceMember).where(WorkspaceMember.user_id == world.ids["editor"]))
        db.commit()
    jobs.fire(r["id"])
    run = _runs(world, r["id"])[0]
    assert run["error_code"] == "report_owner_gone"
    got = world.client.get(f"{API}/report-schedules/{r['id']}", headers=world.h("admin")).json()
    assert got["enabled"] is False
    # An admin turns it back on and takes it over.
    back = world.client.post(f"{API}/report-schedules/{r['id']}/resume", headers=world.h("admin")).json()
    assert back["created_by"] == world.ids["admin"]
    jobs.fire(r["id"])
    assert _runs(world, r["id"])[0]["status"] == "succeeded"


def test_a_crash_is_coded_and_streaks_auto_pause(world, monkeypatch):
    from pycaret_server.analyst_reports import runner

    ds, m, r = _setup(world)

    class Boom:
        kind = "metric"

        def render(self):
            raise RuntimeError("boom")

    monkeypatch.setattr(sources, "build_source", lambda db, s: Boom())
    for _ in range(runner.AUTO_PAUSE_AFTER):
        jobs.fire(r["id"])
    got = world.client.get(f"{API}/report-schedules/{r['id']}", headers=world.h("admin")).json()
    assert got["enabled"] is False and got["consecutive_failures"] == runner.AUTO_PAUSE_AFTER
    assert _runs(world, r["id"])[0]["error_code"] == "report_run_failed"
    assert len([x for x in SENT if "failed" in x["subject"].lower()]) == 1  # once per streak
    resumed = world.client.post(f"{API}/report-schedules/{r['id']}/resume", headers=world.h("admin")).json()
    assert resumed["consecutive_failures"] == 0


def test_a_mail_outage_does_not_fail_the_run(world, monkeypatch):
    def down(msg):
        raise OSError("smtp down")

    monkeypatch.setattr("pycaret_server.mailer.deliver", down)
    ds, m, r = _setup(world)
    run = world.client.post(f"{API}/report-schedules/{r['id']}/send-now", headers=world.h("admin")).json()
    assert run["status"] == "succeeded" and run["delivered_to"]["email"] == []
    assert run["delivery"]["email"]["status"] == "failed"


# -------------------------------------------------------------------- limits


def test_workspace_schedule_cap(world, monkeypatch):
    monkeypatch.setenv("PYCARET_REPORT_MAX_SCHEDULES_PER_WORKSPACE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    ds, m, r = _setup(world)
    r2 = _create(world, _body(ds, m["slug"], name="Second", delivery=_mail_to(world, "editor")))
    assert r2.status_code == 409 and r2.json()["code"] == "report_schedule_limit" and r2.json()["params"]["max"] == 1


def test_recipient_cap(world, monkeypatch):
    monkeypatch.setenv("PYCARET_REPORT_MAX_RECIPIENTS", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    ds = _orders(world)
    m = _metric(world, ds)
    r = _create(world, _body(ds, m["slug"], delivery=_mail_to(world, "editor", "wsadmin")))
    assert r.status_code == 422 and r.json()["code"] == "report_too_many_recipients"
    rec = world.client.get(f"{API}/workspaces/{world.ws}/report-recipients", headers=world.h("editor")).json()
    assert rec["max"] == 1 and "editor@example.com" in [i["email"] for i in rec["items"]]


def test_evaluation_caps_come_from_plan_limits(world, monkeypatch):
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits, get_settings

    cfg = PlanLimits(max_report_schedules=1, max_report_recipients=1, min_report_interval_seconds=900, max_report_runs_per_day=1)
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, ws: ("evaluation", cfg))
    ds = _orders(world)
    m = _metric(world, ds)
    r = _create(world, _body(ds, m["slug"], timetable={"frequency": "interval", "every_minutes": 10}, delivery=_mail_to(world, "editor")))
    assert r.status_code == 402 and r.json()["code"] == "report_interval_too_short" and r.json()["params"]["minutes"] == 15
    r = _create(world, _body(ds, m["slug"], delivery=_mail_to(world, "editor", "wsadmin")))
    assert r.json()["code"] == "report_too_many_recipients"
    ok = _create(world, _body(ds, m["slug"], timetable={"frequency": "interval", "every_minutes": 15}, delivery=_mail_to(world, "editor")))
    assert ok.status_code == 201, ok.text
    second = _create(world, _body(ds, m["slug"], name="B", delivery=_mail_to(world, "editor")))
    assert second.status_code == 402 and second.json()["code"] == "report_schedule_limit"
    sid = ok.json()["id"]
    assert world.client.post(f"{API}/report-schedules/{sid}/send-now", headers=world.h("admin")).status_code == 200
    again = world.client.post(f"{API}/report-schedules/{sid}/send-now", headers=world.h("admin"))
    assert again.status_code == 429 and again.json()["code"] == "report_daily_run_limit"
    lst = world.client.get(f"{API}/workspaces/{world.ws}/report-schedules", headers=world.h("admin")).json()["limits"]
    assert lst["max_schedules"] == 1 and lst["runs_today"] == 1
    get_settings.cache_clear()


def test_scheduled_tick_over_the_daily_cap_is_recorded_not_run(world, monkeypatch):
    monkeypatch.setenv("PYCARET_REPORT_MAX_RUNS_PER_DAY_PER_WORKSPACE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    ds, m, r = _setup(world)
    jobs.fire(r["id"])
    jobs.fire(r["id"])
    hist = _runs(world, r["id"])
    assert [h["status"] for h in hist] == ["failed", "succeeded"]
    assert hist[0]["error_code"] == "report_daily_run_limit"


def test_email_daily_cap_skips_mail_but_not_the_run(world, monkeypatch):
    monkeypatch.setenv("PYCARET_REPORT_MAX_EMAILS_PER_DAY_PER_WORKSPACE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    ds, m, r = _setup(world)  # two recipients, cap one
    run = world.client.post(f"{API}/report-schedules/{r['id']}/send-now", headers=world.h("admin")).json()
    assert run["status"] == "succeeded" and run["delivery"]["email"]["status"] == "limit" and SENT == []


def test_send_now_is_refused_while_a_run_is_going(world):
    from pycaret_server.db import ReportRun
    from pycaret_server.db import session as sess_mod

    ds, m, r = _setup(world)
    with sess_mod.session_factory() as db:
        db.add(ReportRun(schedule_id=r["id"], workspace_id=world.ws, status="running", trigger="schedule"))
        db.commit()
    res = world.client.post(f"{API}/report-schedules/{r['id']}/send-now", headers=world.h("admin"))
    assert res.status_code == 409 and res.json()["code"] == "report_run_in_progress"
    jobs.fire(r["id"])  # a tick skips while the previous run is still going
    assert len(_runs(world, r["id"])) == 1


# ------------------------------------------------------------ database sources


def test_database_sources_need_the_sql_role(world):
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod

    ds, m, r = _setup(world)
    with sess_mod.session_factory() as db:
        db.get(DataSource, ds).kind = "postgres"
        db.commit()
    _, hdr = add_user(world.ws, "nosql@example.com", "viewer")
    assert world.client.get(f"{API}/report-schedules/{r['id']}", headers=hdr).status_code == 403
    assert world.client.get(f"{API}/workspaces/{world.ws}/report-schedules", headers=hdr).json()["items"] == []
    assert world.client.get(f"{API}/report-schedules/{r['id']}/runs", headers=hdr).status_code == 403
    listed = world.client.get(f"{API}/workspaces/{world.ws}/report-schedules", headers=world.h("admin")).json()["items"]
    assert [i["id"] for i in listed] == [r["id"]]


# --------------------------------------------------------- extension: dashboards


def test_another_source_kind_plugs_in_without_touching_the_runner(world):
    class Fixed:
        kind = "fixed"

        def __init__(self, db, sched):
            self.sched = sched

        def render(self):
            return ReportContent(title="Fixed", columns=["k", "v"], rows=[["a", 1.0]], value=7.0, value_label="v")

    def norm(db, user, ws, raw):
        return {"kind": "fixed"}, None

    sources.register_kind(SourceKind("fixed", norm, Fixed, scalar=lambda s: True))
    try:
        r = _create(
            world,
            {
                "name": "Plugged",
                "source": {"kind": "fixed"},
                "timetable": {"frequency": "daily", "hour": 7},
                "mode": "alert",
                "alert": {"op": "gt", "value": 5},
                "delivery": _mail_to(world, "editor"),
            },
        )
        assert r.status_code == 201, r.text
        jobs.fire(r.json()["id"])
        assert len(SENT) == 1 and SENT[0]["attachments"][0][1].strip() == "k,v\na,1.0"
        assert "fixed" in world.client.get(f"{API}/workspaces/{world.ws}/report-schedules", headers=world.h("admin")).json()["limits"]["kinds"]
    finally:
        sources._KINDS.pop("fixed", None)


# ---------------------------------------------------------------- housekeeping


def test_purge_closes_stuck_runs_and_drops_old_history(world):
    from pycaret_server.db import ReportRun
    from pycaret_server.db import session as sess_mod

    ds, m, r = _setup(world)
    old = datetime.now(UTC) - timedelta(days=400)
    with sess_mod.session_factory() as db:
        stuck = ReportRun(schedule_id=r["id"], workspace_id=world.ws, status="running", trigger="schedule")
        ancient = ReportRun(schedule_id=r["id"], workspace_id=world.ws, status="succeeded", trigger="schedule")
        db.add_all([stuck, ancient])
        db.flush()
        stuck.created_at = datetime.now(UTC) - timedelta(hours=3)
        ancient.created_at = old
        db.commit()
        stuck_id, ancient_id = stuck.id, ancient.id
    counts = jobs.purge()
    assert counts == {"stuck": 1, "rows": 1}
    with sess_mod.session_factory() as db:
        assert db.get(ReportRun, ancient_id) is None
        row = db.get(ReportRun, stuck_id)
        assert row.status == "failed" and row.error_code == "report_run_stuck"


def test_a_tick_for_a_deleted_schedule_removes_its_job(world):
    from pycaret_server.scheduler import get_scheduler

    ds, m, r = _setup(world)
    from pycaret_server.db import ReportSchedule
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.delete(db.get(ReportSchedule, r["id"]))
        db.commit()
    jobs.fire(r["id"])
    assert get_scheduler().get_job(jobs.SCHEDULER_PREFIX + r["id"]) is None


def test_scheduler_loads_enabled_reports_at_start(world):
    from pycaret_server.scheduler import get_scheduler

    ds, m, r = _setup(world)
    get_scheduler().remove_job(jobs.SCHEDULER_PREFIX + r["id"])
    assert jobs.register_from_db() >= 1
    assert get_scheduler().get_job(jobs.SCHEDULER_PREFIX + r["id"]) is not None


def test_routes_are_documented_and_demo_accounts_cannot_use_them():
    from pycaret_server.demo import route_restriction
    from pycaret_server.openapi import TAGS

    tags = {t["name"]: t["description"] for t in TAGS} if isinstance(TAGS, list) else dict(TAGS)
    assert tags.get("analyst-reports")
    for method, path in (
        ("POST", "/workspaces/{workspace_id}/report-schedules"),
        ("POST", "/workspaces/{workspace_id}/report-schedules/preview"),
        ("PATCH", "/report-schedules/{schedule_id}"),
        ("POST", "/report-schedules/{schedule_id}/send-now"),
        ("POST", "/report-schedules/{schedule_id}/resume"),
    ):
        assert route_restriction(method, path)
    assert route_restriction("GET", "/workspaces/{workspace_id}/report-schedules") is None


def test_audit_events_are_recorded(world):
    from sqlalchemy import select

    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod

    ds, m, r = _setup(world)
    world.client.post(f"{API}/report-schedules/{r['id']}/send-now", headers=world.h("admin"))
    world.client.patch(f"{API}/report-schedules/{r['id']}", headers=world.h("admin"), json={"name": "B"})
    world.client.delete(f"{API}/report-schedules/{r['id']}", headers=world.h("admin"))
    with sess_mod.session_factory() as db:
        acts = db.scalars(select(AuditLog.action).where(AuditLog.target_id == r["id"])).all()
    for a in ("reports.send_now", "reports.edit", "reports.delete"):
        assert a in acts


def test_saved_query_and_dashboard_sources_are_registered():
    """INT22b: saved SQL queries and dashboards are report sources (analyst-sql / analyst-dash seams)."""
    from pycaret_server.analyst_reports import sources

    assert {"metric", "query_plan", "saved_query", "dashboard"} <= set(sources.kinds())
    assert sources.get_kind("dashboard").scalar({"kind": "dashboard"}) is False
