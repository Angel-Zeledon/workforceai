"""Requests to data science and saved queries (mocked HTTP)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from mlflow_es import Client

BASE = "https://api.test"
API = f"{BASE}/api/v1"


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test", max_retries=0)
    c._http.sleep = lambda s: None
    return c


def body(route) -> dict:
    return json.loads(route.calls[0].request.content)


@respx.mock
def test_create_and_follow_a_request(client):
    create = respx.post(f"{API}/workspaces/w1/requests").mock(
        return_value=httpx.Response(201, json={"id": "r1", "number": 1, "status": "open"})
    )
    r = client.requests.create(
        "w1",
        "Why do renewals drop?",
        "Which accounts are at risk?",
        target_metric="renewal_rate",
        priority="high",
        context_kind="query",
        context_id="q1",
    )
    assert r["id"] == "r1"
    sent = body(create)
    assert sent["title"] == "Why do renewals drop?" and sent["priority"] == "high"
    assert (
        sent["context_kind"] == "query" and sent["context_id"] == "q1" and sent["context"] is None
    )

    listing = respx.get(f"{API}/workspaces/w1/requests").mock(
        return_value=httpx.Response(200, json={"items": [], "total": 0, "counts": {}, "usage": {}})
    )
    client.requests.list("w1", status=["open", "accepted"], mine="asked", q="renewal")
    q = dict(listing.calls[0].request.url.params)
    assert q["status"] == "open,accepted" and q["mine"] == "asked" and q["q"] == "renewal"


@respx.mock
def test_the_triage_verbs(client):
    base = f"{API}/workspaces/w1/requests/r1"
    accept = respx.post(f"{base}/accept").mock(
        return_value=httpx.Response(200, json={"request": {}, "setup": {}})
    )
    respx.post(f"{base}/start").mock(
        return_value=httpx.Response(200, json={"status": "in_progress"})
    )
    decline = respx.post(f"{base}/decline").mock(return_value=httpx.Response(200, json={}))
    deliver = respx.post(f"{base}/deliver").mock(
        return_value=httpx.Response(200, json={"status": "delivered"})
    )
    link = respx.post(f"{base}/links").mock(return_value=httpx.Response(200, json={}))
    unlink = respx.delete(f"{base}/links/run/x1").mock(return_value=httpx.Response(200, json={}))
    comment = respx.post(f"{base}/comments").mock(return_value=httpx.Response(201, json={}))
    brief = respx.put(f"{base}/brief").mock(return_value=httpx.Response(200, json={}))
    draft = respx.post(f"{API}/llm/workspaces/w1/requests/r1/brief-draft").mock(
        return_value=httpx.Response(200, json={"brief": "b", "source": "template"})
    )

    client.requests.accept("w1", "r1", materialize=False, project_name="P")
    assert body(accept) == {
        "assignee_id": None,
        "create_project": True,
        "materialize": False,
        "project_name": "P",
        "brief": None,
    }
    assert client.requests.start("w1", "r1")["status"] == "in_progress"
    client.requests.decline("w1", "r1", "out of scope")
    assert body(decline) == {"reason": "out of scope"}
    client.requests.link("w1", "r1", [{"kind": "run", "id": "x1"}])
    assert body(link) == {"links": [{"kind": "run", "id": "x1"}]}
    client.requests.unlink("w1", "r1", "run", "x1")
    assert unlink.called
    out = client.requests.deliver(
        "w1", "r1", links=[{"kind": "registered_model", "id": "m1"}], note="done"
    )
    assert out["status"] == "delivered"
    assert body(deliver) == {"links": [{"kind": "registered_model", "id": "m1"}], "note": "done"}
    client.requests.comment("w1", "r1", "hello @dani")
    assert body(comment) == {"body": "hello @dani"}
    client.requests.save_brief("w1", "r1", "plan", by="assistant")
    assert body(brief) == {"brief": "plan", "by": "assistant"}
    assert client.requests.draft_brief("w1", "r1")["source"] == "template"
    assert draft.called


@respx.mock
def test_run_a_saved_query_and_get_a_frame(client):
    run = respx.post(f"{API}/workspaces/w1/queries/saved/q1/run").mock(
        return_value=httpx.Response(
            200,
            json={
                "columns": [{"name": "region", "type": "text"}, {"name": "u", "type": "integer"}],
                "rows": [["north", 4], ["south", 2]],
                "row_count": 2,
                "truncated": False,
            },
        )
    )
    out = client.queries.run("w1", "q1", params={"m": 1}, limit=10, version=2)
    assert out["row_count"] == 2
    assert body(run) == {"params": {"m": 1}, "limit": 10}
    assert dict(run.calls[0].request.url.params) == {"version": "2"}
    pd = pytest.importorskip("pandas")
    df = client.queries.frame("w1", "q1")
    assert isinstance(df, pd.DataFrame) and list(df.columns) == ["region", "u"] and len(df) == 2


@respx.mock
def test_materialise_a_query_and_a_pivot(client):
    mq = respx.post(f"{API}/workspaces/w1/queries/saved/q1/materialize").mock(
        return_value=httpx.Response(
            201, json={"id": "m1", "outcome": {"status": "ok", "version": 1}}
        )
    )
    mp = respx.post(f"{API}/workspaces/w1/pivots/p1/materialize").mock(
        return_value=httpx.Response(201, json={"id": "m2"})
    )
    r = client.queries.materialize(
        "w1", "q1", name="Kept", frequency="daily", hour=4, row_limit=1000
    )
    assert r["outcome"]["version"] == 1
    assert body(mq) == {
        "name": "Kept",
        "params": {},
        "row_limit": 1000,
        "run_now": True,
        "frequency": "daily",
        "hour": 4,
        "weekday": None,
    }
    client.queries.materialize_pivot("w1", "p1", frequency="weekly", weekday=2)
    assert body(mp)["frequency"] == "weekly" and body(mp)["weekday"] == 2

    respx.get(f"{API}/workspaces/w1/materializations/m1/versions").mock(
        return_value=httpx.Response(
            200, json={"items": [{"version": 2}, {"version": 1}], "data_source_id": "d1"}
        )
    )
    assert [v["version"] for v in client.queries.versions("w1", "m1")] == [2, 1]
    sched = respx.put(f"{API}/workspaces/w1/materializations/m1/schedule").mock(
        return_value=httpx.Response(200, json={})
    )
    client.queries.schedule("w1", "m1", "hourly")
    assert body(sched) == {"frequency": "hourly", "hour": None, "weekday": None}
    run = respx.post(f"{API}/workspaces/w1/materializations/m1/run").mock(
        return_value=httpx.Response(200, json={"outcome": {"status": "unchanged"}})
    )
    assert client.queries.run_materialization("w1", "m1")["outcome"]["status"] == "unchanged"
    assert run.called
    respx.delete(f"{API}/workspaces/w1/materializations/m1").mock(return_value=httpx.Response(204))
    assert client.queries.delete_materialization("w1", "m1") is None
