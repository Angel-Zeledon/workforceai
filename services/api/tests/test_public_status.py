"""Public status page data."""

from __future__ import annotations

from _project_world import client  # noqa: F401


def test_status_is_public_and_has_90_days(client):
    from pycaret_server import status_page

    status_page.reset()
    r = client.get("/api/v1/public/status")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "operational"
    assert [c["id"] for c in body["components"]] == ["api", "database", "predictions", "training"]
    assert all(len(c["days"]) == 90 for c in body["components"])
    assert body["components"][0]["days"][-1]["uptime"] == 100.0
    assert "max-age" in r.headers["cache-control"]


def test_failures_lower_uptime_and_reach_the_feed(client, monkeypatch):
    from pycaret_server import status_page

    status_page.reset()
    monkeypatch.setattr(status_page, "_check_predictions", lambda: False)
    status_page.run_probe()
    status_page.run_probe()
    status_page._cache = None  # noqa: SLF001
    body = client.get("/api/v1/public/status").json()
    pred = next(c for c in body["components"] if c["id"] == "predictions")
    assert pred["state"] == "degraded" and pred["days"][-1]["uptime"] == 0.0
    assert body["state"] == "degraded"
    feed = client.get("/api/v1/public/status/feed.xml")
    assert feed.headers["content-type"].startswith("application/atom+xml")
    assert "predictions" in feed.text and "<entry>" in feed.text
    status_page.reset()
