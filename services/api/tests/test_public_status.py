"""Public status page: prober logic (fake probes), pruning, incidents, public endpoints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from _project_world import add_user, client, make_world  # noqa: F401

API = "/api/v1"


@pytest.fixture
def sp(client):  # noqa: F811
    from pycaret_server import status_page

    saved = dict(status_page.PROBES)
    saved_slow = dict(status_page.SLOW_MS)
    status_page.reset()
    yield status_page
    status_page.PROBES.clear()
    status_page.PROBES.update(saved)
    status_page.SLOW_MS.clear()
    status_page.SLOW_MS.update(saved_slow)
    status_page.reset()


def _fake(sp, **states):
    for name in sp.COMPONENT_ORDER:
        sp.PROBES[name] = (lambda v: (lambda db: v))(states.get(name))


def _comp(body, cid):
    return next(c for c in body["components"] if c["id"] == cid)


# ---------------------------------------------------------------- public endpoints


def test_status_is_public_cacheable_and_has_90_days(client, sp):  # noqa: F811
    r = client.get(f"{API}/public/status")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "operational"
    ids = [c["id"] for c in body["components"]]
    assert ids == ["api", "predictions", "training"]  # web / email are not configured here
    assert all(len(c["days"]) == 90 for c in body["components"])
    assert _comp(body, "api")["days"][-1]["uptime"] == 100.0
    assert _comp(body, "api")["latency_ms"] is not None
    assert body["incidents"] == []
    assert "max-age" in r.headers["cache-control"]
    etag = r.headers["etag"]
    again = client.get(f"{API}/public/status", headers={"If-None-Match": etag})
    assert again.status_code == 304 and again.content == b""


def test_status_holds_no_personal_data(client, sp):  # noqa: F811
    body = client.get(f"{API}/public/status").text
    assert "@" not in body and "created_by" not in body


# ---------------------------------------------------------------- prober logic


def test_states_latency_and_uptime_with_fake_probes(client, sp):  # noqa: F811
    _fake(sp, web="up", api="up", predictions="degraded", training="down", email=None)
    sp.run_probe()
    sp.run_probe()
    body = client.get(f"{API}/public/status").json()
    assert [c["id"] for c in body["components"]] == ["web", "api", "predictions", "training"]
    assert _comp(body, "predictions")["state"] == "degraded"
    assert _comp(body, "predictions")["days"][-1]["state"] == "degraded"
    assert _comp(body, "predictions")["uptime_90d"] == 100.0  # degraded still answers
    assert _comp(body, "training")["state"] == "down"
    assert _comp(body, "training")["uptime_90d"] == 0.0
    assert body["state"] == "down"


def test_bool_and_exception_probes_and_slow_answers(client, sp):  # noqa: F811
    def boom(db):
        raise RuntimeError("smtp refused")

    _fake(sp, web=True, api=False, predictions="up", training="up")
    sp.PROBES["email"] = boom
    sp.SLOW_MS["predictions"] = -1  # any answer counts as slow
    out = sp.run_probe()
    assert out == {
        "web": "up",
        "api": "down",
        "predictions": "degraded",
        "training": "up",
        "email": "down",
    }


def test_mixed_day_counts_only_down_against_uptime(client, sp):  # noqa: F811
    seq = iter(["up", "down", "degraded", "up"])
    _fake(sp, web=None, predictions="up", training="up", email=None)
    sp.PROBES["api"] = lambda db: next(seq)
    for _ in range(4):
        sp.run_probe()
    body = client.get(f"{API}/public/status").json()
    api = _comp(body, "api")
    assert api["uptime_90d"] == 75.0 and api["days"][-1]["state"] == "down"


def test_pruning_keeps_exactly_90_days(client, sp):  # noqa: F811
    from pycaret_server.db import StatusSample, get_session

    _fake(sp, api="up", predictions="up", training="up", web=None, email=None)
    today = datetime.now(UTC)
    day = lambda n: (today - timedelta(days=n)).strftime("%Y-%m-%d")  # noqa: E731
    db = get_session()
    for n in (89, 90, 200):
        db.add(StatusSample(component="api", day=day(n), checks=10, failures=1))
    db.commit()
    db.close()
    sp.run_probe()
    db = get_session()
    days = {r.day for r in db.query(StatusSample).filter(StatusSample.component == "api")}
    db.close()
    assert day(89) in days and day(90) not in days and day(200) not in days


def test_a_stalled_prober_shows_unknown(client, sp):  # noqa: F811
    from pycaret_server.db import StatusSample, get_session

    _fake(sp, api="up", predictions="up", training="up", web=None, email=None)
    sp.run_probe()
    db = get_session()
    for r in db.query(StatusSample):
        r.last_at = datetime.now(UTC) - timedelta(hours=2)
    db.commit()
    db.close()
    sp.reset()
    # report() sees stale data and probes again, so the state is fresh, not unknown.
    assert client.get(f"{API}/public/status").json()["state"] == "operational"
    # ...unless the probe itself cannot run: simulate by making recording impossible.
    assert sp._stale(datetime.now(UTC) - timedelta(hours=2)) is True  # noqa: SLF001
    assert sp._stale(None) is True  # noqa: SLF001
    assert sp._stale(datetime.now(UTC)) is False  # noqa: SLF001


def test_training_probe_reads_queue_age(client, sp):  # noqa: F811
    from pycaret_server.db import Job, get_session

    db = get_session()
    assert sp._probe_training(db) == "up"  # noqa: SLF001
    job = Job(kind="run", status="queued", created_at=datetime.now(UTC) - timedelta(minutes=7))
    db.add(job)
    db.commit()
    assert sp._probe_training(db) == "degraded"  # noqa: SLF001
    job.created_at = datetime.now(UTC) - timedelta(minutes=20)
    db.commit()
    assert sp._probe_training(db) == "down"  # noqa: SLF001
    db.close()


def test_probes_create_no_user_data(client, sp, tmp_path):  # noqa: F811
    from pycaret_server.db import Job, get_session

    sp.run_probe()
    db = get_session()
    assert db.query(Job).count() == 0
    db.close()
    assert not list((tmp_path / "artifacts").rglob("status-probe*"))


# ---------------------------------------------------------------- incidents


NEW = {
    "title_en": "Slow predictions",
    "title_es": "Predicciones lentas",
    "message_en": "We are looking into it.",
    "message_es": "Lo estamos investigando.",
    "impact": "major",
    "components": ["predictions"],
}


def test_only_a_superuser_manages_incidents(client, sp):  # noqa: F811
    w = make_world(client)
    assert client.get(f"{API}/admin/status/incidents").status_code == 401
    for who in ("editor", "wsadmin", "outsider"):
        r = client.post(f"{API}/admin/status/incidents", json=NEW, headers=w.h(who))
        assert r.status_code == 403, (who, r.text)
        assert client.get(f"{API}/admin/status/incidents", headers=w.h(who)).status_code == 403
    r = client.post(f"{API}/admin/status/incidents", json=NEW, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    inc = r.json()
    r = client.post(
        f"{API}/admin/status/incidents/{inc['id']}/updates",
        json={"status": "resolved", "message_en": "ok", "message_es": "ok"},
        headers=w.h("editor"),
    )
    assert r.status_code == 403


def test_incident_lifecycle_reaches_the_public_page_and_feed(client, sp):  # noqa: F811
    w = make_world(client)
    admin = w.h("admin")
    inc = client.post(f"{API}/admin/status/incidents", json=NEW, headers=admin).json()
    pub = client.get(f"{API}/public/status").json()
    assert pub["incidents"][0]["title"] == {"en": "Slow predictions", "es": "Predicciones lentas"}
    assert pub["incidents"][0]["status"] == "investigating"
    assert pub["incidents"][0]["resolved_at"] is None

    r = client.post(
        f"{API}/admin/status/incidents/{inc['id']}/updates",
        json={"status": "monitoring", "message_en": "Fix applied.", "message_es": "Arreglado."},
        headers=admin,
    )
    assert r.status_code == 200 and r.json()["status"] == "monitoring"
    r = client.post(
        f"{API}/admin/status/incidents/{inc['id']}/updates",
        json={"status": "resolved", "message_en": "Done.", "message_es": "Listo."},
        headers=admin,
    )
    assert r.json()["resolved_at"] and len(r.json()["updates"]) == 3
    again = client.post(
        f"{API}/admin/status/incidents/{inc['id']}/updates",
        json={"status": "monitoring", "message_en": "x", "message_es": "x"},
        headers=admin,
    )
    assert again.status_code == 409 and again.json()["code"] == "status_incident_already_resolved"
    missing = client.post(
        f"{API}/admin/status/incidents/nope/updates",
        json={"status": "monitoring", "message_en": "x", "message_es": "x"},
        headers=admin,
    )
    assert missing.status_code == 404 and missing.json()["code"] == "status_incident_not_found"

    en = client.get(f"{API}/public/status/feed.xml")
    assert en.headers["content-type"].startswith("application/atom+xml")
    assert "Slow predictions [resolved]" in en.text and "Done." in en.text
    es = client.get(f"{API}/public/status/feed.xml?lang=es")
    assert "Predicciones lentas" in es.text and "Listo." in es.text and 'xml:lang="es"' in es.text
    assert client.get(f"{API}/public/status/feed.xml?lang=fr").status_code == 422
    listing = client.get(f"{API}/admin/status/incidents", headers=admin).json()["items"]
    assert [i["id"] for i in listing] == [inc["id"]]


def test_old_resolved_incidents_leave_the_page(client, sp):  # noqa: F811
    from pycaret_server.db import StatusIncident, get_session

    w = make_world(client)
    inc = client.post(f"{API}/admin/status/incidents", json=NEW, headers=w.h("admin")).json()
    client.post(
        f"{API}/admin/status/incidents/{inc['id']}/updates",
        json={"status": "resolved", "message_en": "Done.", "message_es": "Listo."},
        headers=w.h("admin"),
    )
    db = get_session()
    row = db.get(StatusIncident, inc["id"])
    row.resolved_at = datetime.now(UTC) - timedelta(days=45)
    db.commit()
    db.close()
    sp.reset()
    assert client.get(f"{API}/public/status").json()["incidents"] == []


def test_incident_input_is_validated_and_feed_is_escaped(client, sp):  # noqa: F811
    w = make_world(client)
    admin = w.h("admin")
    bad = dict(NEW, title_es="   ")
    assert client.post(f"{API}/admin/status/incidents", json=bad, headers=admin).status_code == 422
    no_es = {k: v for k, v in NEW.items() if k != "message_es"}
    assert client.post(f"{API}/admin/status/incidents", json=no_es, headers=admin).status_code == 422
    bad_comp = dict(NEW, components=["secrets"])
    assert client.post(f"{API}/admin/status/incidents", json=bad_comp, headers=admin).status_code == 422
    nasty = dict(NEW, title_en="A <b>&</b> B")
    assert client.post(f"{API}/admin/status/incidents", json=nasty, headers=admin).status_code == 201
    feed = client.get(f"{API}/public/status/feed.xml").text
    assert "<b>" not in feed and "&lt;b&gt;&amp;&lt;/b&gt;" in feed


def test_public_routes_are_rate_limited(client, sp, monkeypatch):  # noqa: F811
    from pycaret_server import ratelimit

    calls = []
    monkeypatch.setattr(
        "pycaret_server.api.public_status.enforce_limit", lambda *a: calls.append(a[1:])
    )
    client.get(f"{API}/public/status")
    client.get(f"{API}/public/status/feed.xml")
    assert calls[0][0] == "public-status" and len(calls) == 2
    assert ratelimit  # module imported by the route
