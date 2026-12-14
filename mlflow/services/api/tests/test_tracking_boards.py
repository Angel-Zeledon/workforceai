"""Dashboards of panels and threshold alerts on run metrics (HTTP level)."""

from __future__ import annotations

import pytest
from test_tracking import T, World, client  # noqa: F401

API = "/api/v1"


@pytest.fixture
def w(client) -> World:  # noqa: F811
    return World(client)


def _metric(w: World, rid: str, key: str, value: float, step: int) -> None:
    r = w.c.post(
        f"{T}/runs/{rid}/metrics",
        json={"metrics": [{"key": key, "value": value, "step": step}]},
        headers=w.admin,
    )
    assert r.status_code == 200, r.text


def _rules(w: World) -> str:
    return f"{API}/workspaces/{w.ws}/tracking/alert-rules"


def _events(w: World, **q) -> list[dict]:
    r = w.c.get(f"{API}/workspaces/{w.ws}/tracking/alert-events", params=q, headers=w.admin)
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ alerts


def test_alert_opens_once_and_resolves(w: World, monkeypatch) -> None:
    from pycaret_server.monitoring import delivery
    from pycaret_server.tracking import alerts

    sent: list[dict] = []
    monkeypatch.setattr(alerts, "SYNC", True)
    monkeypatch.setattr(delivery, "deliver_fired_rule", lambda fired: (sent.append(fired) or (True, None)))
    r = w.c.post(
        _rules(w),
        json={
            "name": "loss too high",
            "metric_key": "val_loss",
            "op": "gt",
            "threshold": 2.0,
            "consecutive": 2,
            "channels": [{"kind": "webhook", "config": {"url": "https://hooks.example.com/x"}}],
        },
        headers=w.admin,
    )
    assert r.status_code == 201, r.text
    rule = r.json()
    assert rule["channels"] == [{"kind": "webhook"}]  # the address is never read back
    rid = w.run()["id"]

    _metric(w, rid, "val_loss", 3.0, 0)  # one point is not enough (consecutive = 2)
    assert _events(w) == []
    _metric(w, rid, "val_loss", 3.5, 1)
    ev = _events(w)
    assert len(ev) == 1 and ev[0]["status"] == "open" and ev[0]["value"] == 3.5 and ev[0]["rule_name"] == "loss too high"
    assert len(sent) == 1 and sent[0]["destination_kind"] == "webhook" and sent[0]["run_id"] == rid
    assert ev[0]["delivery"] == {"webhook_0": "sent"}

    _metric(w, rid, "val_loss", 4.0, 2)  # still breaching: no second event, no second message
    assert len(_events(w)) == 1 and len(sent) == 1

    _metric(w, rid, "val_loss", 1.0, 3)  # back inside: the event resolves
    assert _events(w)[0]["status"] == "resolved"
    _metric(w, rid, "val_loss", 5.0, 4)
    _metric(w, rid, "val_loss", 5.0, 5)  # a new breach opens a new event
    assert [e["status"] for e in _events(w)] == ["open", "resolved"] and len(sent) == 2
    assert _events(w, status="open")[0]["step"] == 5
    assert w.c.get(f"{API}/workspaces/{w.ws}/tracking/alert-rules", headers=w.admin).json()[0]["last_fired_at"]


def test_alert_ignores_other_metrics_paused_rules_and_other_experiments(w: World, monkeypatch) -> None:
    from pycaret_server.tracking import alerts

    monkeypatch.setattr(alerts, "SYNC", True)
    exp = w.experiment(name="scoped")
    other = w.experiment(name="other")
    r = w.c.post(
        _rules(w),
        json={"name": "s", "metric_key": "acc", "op": "lt", "threshold": 0.5, "experiment_id": exp},
        headers=w.admin,
    )
    assert r.status_code == 201
    rule_id = r.json()["id"]
    in_scope = w.run(experiment_id=exp)["id"]
    out_of_scope = w.run(experiment_id=other)["id"]
    _metric(w, out_of_scope, "acc", 0.1, 0)
    _metric(w, in_scope, "loss", 9.0, 0)
    assert _events(w) == []
    p = w.c.patch(f"{API}/tracking/alert-rules/{rule_id}", json={"enabled": False}, headers=w.admin)
    assert p.status_code == 200 and p.json()["enabled"] is False
    _metric(w, in_scope, "acc", 0.1, 1)
    assert _events(w) == []
    w.c.patch(f"{API}/tracking/alert-rules/{rule_id}", json={"enabled": True}, headers=w.admin)
    _metric(w, in_scope, "acc", 0.2, 2)
    assert len(_events(w, run_id=in_scope)) == 1


def test_alert_rule_validation_and_permissions(w: World) -> None:
    base = {"name": "n", "metric_key": "m", "op": "gt", "threshold": 1}
    r = w.c.post(_rules(w), json={**base, "op": "eq"}, headers=w.admin)
    assert r.status_code == 422 and r.json()["code"] == "tracking_alert_op_invalid"
    r = w.c.post(_rules(w), json={**base, "channels": [{"kind": "sms", "config": {}}]}, headers=w.admin)
    assert r.status_code == 422 and r.json()["code"] == "tracking_alert_channels_invalid"
    r = w.c.post(_rules(w), json={**base, "channels": [{"kind": "email", "config": {"to": ["nobody"]}}]}, headers=w.admin)
    assert r.status_code == 422 and r.json()["code"] == "tracking_alert_channels_invalid"
    r = w.c.post(_rules(w), json={**base, "channels": [{"kind": "slack", "config": {"webhook_url": "ftp://x"}}]}, headers=w.admin)
    assert r.status_code == 422
    viewer = w.user("viewer@example.com", role="viewer")
    assert w.c.post(_rules(w), json=base, headers=viewer).status_code == 403
    assert w.c.get(_rules(w), headers=viewer).status_code == 200
    created = w.c.post(_rules(w), json=base, headers=w.admin).json()
    assert w.c.delete(f"{API}/tracking/alert-rules/{created['id']}", headers=viewer).status_code == 403
    assert w.c.delete(f"{API}/tracking/alert-rules/{created['id']}", headers=w.admin).status_code == 204
    assert w.c.delete(f"{API}/tracking/alert-rules/{created['id']}", headers=w.admin).status_code == 404


def test_alert_rule_cap(make) -> None:
    c = make(PYCARET_TRACKING_MAX_ALERT_RULES_PER_WORKSPACE="2")
    w = World(c)
    body = {"name": "n", "metric_key": "m", "op": "gt", "threshold": 1}
    assert w.c.post(_rules(w), json=body, headers=w.admin).status_code == 201
    assert w.c.post(_rules(w), json=body, headers=w.admin).status_code == 201
    r = w.c.post(_rules(w), json=body, headers=w.admin)
    assert r.status_code == 422 and r.json()["code"] == "tracking_workspace_limit"


def test_alert_failure_never_breaks_logging(w: World, monkeypatch) -> None:
    from pycaret_server.tracking import alerts

    w.c.post(_rules(w), json={"name": "n", "metric_key": "m", "op": "gt", "threshold": 0}, headers=w.admin)
    monkeypatch.setattr(alerts, "_check_rule", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    rid = w.run()["id"]
    r = w.c.post(f"{T}/runs/{rid}/metrics", json={"metrics": [{"key": "m", "value": 1.0}]}, headers=w.admin)
    assert r.status_code == 200


# ------------------------------------------------------------------ dashboards


def _dash_url(w: World) -> str:
    return f"{API}/workspaces/{w.ws}/tracking/dashboards"


def _three_runs(w: World) -> tuple[str, list[str]]:
    exp = w.experiment(name="boards")
    ids = []
    for i, lr in enumerate(("0.1", "0.01", "0.001")):
        rid = w.run(experiment_id=exp, name=f"r{i}", params={"lr": lr}, tags={"team": "ml"})["id"]
        for step in range(3):
            _metric(w, rid, "loss", 1.0 / (step + 1 + i), step)
        _metric(w, rid, "auc", 0.7 + 0.1 * i, 0)
        ids.append(rid)
    return exp, ids


def test_dashboard_crud_and_live_data(w: World) -> None:
    exp, ids = _three_runs(w)
    runs = {"experiment_id": exp, "filter": "metrics.auc > 0.65", "order_by": ["metrics.auc DESC"], "limit": 5}
    panels = [
        {"type": "line", "title": "loss", "runs": runs, "metrics": ["loss"], "smoothing": 0.3},
        {"type": "scatter", "runs": runs, "x": "params.lr", "y": "metrics.auc"},
        {"type": "bar", "runs": {"run_ids": ids}, "metric": "auc"},
        {"type": "table", "runs": runs, "columns": ["params.lr", "metrics.auc", "tags.team"]},
        {"type": "parallel", "runs": runs, "columns": ["params.lr", "metrics.auc", "metrics.loss"]},
        {"type": "media", "runs": {"run_ids": ids[:1]}, "path": "plots/a.png"},
        {"type": "markdown", "text": "# notes"},
    ]
    r = w.c.post(_dash_url(w), json={"project_id": w.project, "name": "main", "panels": panels}, headers=w.admin)
    assert r.status_code == 201, r.text
    d = r.json()
    assert [p["id"] for p in d["panels"]] == [f"p{i}" for i in range(1, 8)]
    dup = w.c.post(_dash_url(w), json={"project_id": w.project, "name": "main"}, headers=w.admin)
    assert dup.status_code == 409 and dup.json()["code"] == "tracking_dashboard_name_taken"

    listing = w.c.get(_dash_url(w), params={"project_id": w.project}, headers=w.admin).json()
    assert listing[0]["panel_count"] == 7 and "panels" not in listing[0]

    data = w.c.get(f"{API}/tracking/dashboards/{d['id']}/data", headers=w.admin).json()["panels"]
    line = data["p1"]["series"]
    assert {s["run"] for s in line} == {"r0", "r1", "r2"} and all(len(s["points"]) == 3 for s in line)
    assert len(data["p2"]["points"]) == 3
    assert {b["name"] for b in data["p3"]["bars"]} == {"r0", "r1", "r2"}
    tbl = data["p4"]
    assert tbl["columns"] == ["params.lr", "metrics.auc", "tags.team"]
    assert tbl["rows"][0]["name"] == "r2" and tbl["rows"][0]["values"][2] == "ml"  # ordered by auc DESC
    assert data["p5"]["rows"][0]["values"][0] == 0.001  # parallel axes are numbers
    assert data["p6"]["items"][0]["size"] is None  # run exists, file does not
    assert "p7" in data

    saved = w.c.put(
        f"{API}/tracking/dashboards/{d['id']}",
        json={"name": "renamed", "panels": panels[:2]},
        headers=w.admin,
    )
    assert saved.status_code == 200 and saved.json()["name"] == "renamed" and len(saved.json()["panels"]) == 2
    assert w.c.delete(f"{API}/tracking/dashboards/{d['id']}", headers=w.admin).status_code == 204
    assert w.c.get(f"{API}/tracking/dashboards/{d['id']}", headers=w.admin).status_code == 404


def test_dashboard_validation_caps_and_permissions(make) -> None:
    c = make(PYCARET_TRACKING_MAX_DASHBOARD_PANELS="2", PYCARET_TRACKING_MAX_DASHBOARDS_PER_PROJECT="2")
    w = World(c)
    url = _dash_url(w)
    mk = lambda name, panels=None, h=None: w.c.post(  # noqa: E731
        url, json={"project_id": w.project, "name": name, "panels": panels or []}, headers=h or w.admin
    )
    bad = mk("a", [{"type": "line", "runs": {"run_ids": []}, "metrics": ["m"], "smoothing": 5}])
    assert bad.status_code == 422 and bad.json()["code"] == "tracking_dashboard_panel_invalid"
    bad = mk("a", [{"type": "scatter", "runs": {}, "x": "oops"}])
    assert bad.status_code == 422 and bad.json()["code"] == "tracking_dashboard_panel_invalid"
    bad = mk("a", [{"type": "nope"}])
    assert bad.status_code == 422
    many = mk("a", [{"type": "markdown", "text": "x"}] * 3)
    assert many.status_code == 422 and many.json()["code"] == "tracking_dashboard_too_many_panels"
    assert mk("  ").status_code == 422
    assert mk("one").status_code == 201 and mk("two").status_code == 201
    over = mk("three")
    assert over.status_code == 422 and over.json()["code"] == "tracking_workspace_limit"
    viewer = w.user("v@example.com", role="viewer")
    assert mk("v", h=viewer).status_code == 403
    assert w.c.get(url, headers=viewer).status_code == 200


def test_dashboard_hides_runs_the_caller_cannot_read(w: World) -> None:
    exp, ids = _three_runs(w)
    d = w.c.post(
        _dash_url(w),
        json={"project_id": w.project, "name": "b", "panels": [{"type": "bar", "runs": {"run_ids": [*ids, "nope"]}, "metric": "auc"}]},
        headers=w.admin,
    ).json()
    data = w.c.get(f"{API}/tracking/dashboards/{d['id']}/data", headers=w.admin).json()["panels"]["p1"]
    assert data["hidden"] == 1 and len(data["bars"]) == 3
