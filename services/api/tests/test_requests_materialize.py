"""Data-science requests and materialised datasets: the flow, the permissions, the caps, the lineage.

Real routes on a throwaway SQLite database. No network: uploads are the data.
"""

from __future__ import annotations

import io

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from test_security_datasources import _admin, _user, _ws
from test_security_datasources import client as _client_fixture

client = _client_fixture
API = "/api/v1"
CSV = b"region,units,price\nnorth,1,1.5\nsouth,2,2.5\nnorth,3,3.5\neast,4,4.5\n"


class World:
    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.admin = _admin(client)
        self.ws = _ws(client, self.admin)
        r = client.post(
            f"{API}/workspaces/{self.ws}/data-sources/upload",
            headers=self.admin,
            data={"name": "sales"},
            files={"file": ("sales.csv", io.BytesIO(CSV), "text/csv")},
        )
        assert r.status_code == 201, r.text
        self.ds = r.json()["id"]
        self.analyst_id, self.analyst = _user("ana@example.com", self.ws, "analyst")
        self.other_id, self.other = _user("bea@example.com", self.ws, "analyst")
        self.ds_id, self.dsci = _user("dani@example.com", self.ws, "data_scientist")
        self.viewer_id, self.viewer = _user("vera@example.com", self.ws, "viewer")

    # ------------------------------------------------------------- saved things

    def query(self, name: str = "by region", sql: str | None = None, **over) -> dict:
        body = {
            "name": name,
            "data_source_id": self.ds,
            "sql": sql
            or "SELECT region, SUM(units) AS u FROM data WHERE units > :m GROUP BY region ORDER BY region",
            "parameters": [{"name": "m", "type": "integer", "default": 0}],
        }
        body.update(over)
        r = self.client.post(
            f"{API}/workspaces/{self.ws}/queries/saved", headers=self.dsci, json=body
        )
        assert r.status_code == 201, r.text
        return r.json()

    def pivot(self, name: str = "units by region") -> dict:
        spec = {
            "rows": [{"column": "region"}],
            "columns": [],
            "measures": [{"fn": "sum", "column": "units", "as": "units"}],
        }
        r = self.client.post(
            f"{API}/workspaces/{self.ws}/pivots",
            headers=self.dsci,
            json={"name": name, "data_source_id": self.ds, "spec": spec},
        )
        assert r.status_code == 201, r.text
        return r.json()

    # --------------------------------------------------------------- requests

    def ask(self, headers=None, **over):
        body = {"title": "Why do units drop?", "question": "Which regions are slowing and why?"}
        body.update(over)
        return self.client.post(
            f"{API}/workspaces/{self.ws}/requests", headers=headers or self.analyst, json=body
        )

    def act(self, rid: str, verb: str, headers=None, **body):
        return self.client.post(
            f"{API}/workspaces/{self.ws}/requests/{rid}/{verb}",
            headers=headers or self.dsci,
            json=body or None,
        )


@pytest.fixture
def w(client) -> World:
    return World(client)


# ---------------------------------------------------------------------------- requests


def test_an_analyst_asks_and_the_team_runs_the_whole_flow(w: World) -> None:
    q = w.query()
    r = w.ask(
        priority="high",
        target_metric="units",
        due_date="2030-01-31",
        context_kind="query",
        context_id=q["id"],
    )
    assert r.status_code == 201, r.text
    req = r.json()
    assert req["number"] == 1 and req["status"] == "open" and req["priority"] == "high"
    assert req["context"]["kind"] == "query" and req["context"]["name"] == "by region"
    assert req["context"]["snapshot"]["sql"].startswith("SELECT region")
    rid = req["id"]

    # the second request gets the next number
    assert w.ask(title="Second").json()["number"] == 2

    # accepting opens a draft project, materialises the query's data and writes a brief
    a = w.act(rid, "accept")
    assert a.status_code == 200, a.text
    body = a.json()
    assert body["request"]["status"] == "accepted" and body["request"]["assignee"]["name"] == "dani"
    setup = body["setup"]
    assert setup["project_id"] and setup["materialize_error"] is None
    assert setup["materialization"]["status"] == "ok" and setup["materialization"]["version"] == 1
    got = body["request"]
    assert got["data_source_id"] and got["materialization_id"] == setup["materialization"]["id"]
    assert got["brief_by"] == "template" and "Which regions are slowing" in got["brief"]

    ds = w.client.get(f"{API}/data-sources/{got['data_source_id']}", headers=w.dsci)
    assert ds.status_code == 200
    rows = w.client.get(
        f"{API}/workspaces/{w.ws}/materializations/{got['materialization_id']}/versions",
        headers=w.dsci,
    ).json()
    assert [v["version"] for v in rows["items"]] == [1] and rows["items"][0]["row_count"] == 3

    # start, comment with a mention, deliver with a link
    assert w.act(rid, "start").json()["status"] == "in_progress"
    c = w.client.post(
        f"{API}/workspaces/{w.ws}/requests/{rid}/comments",
        headers=w.analyst,
        json={"body": "Thanks @dani, split by region?"},
    )
    assert c.status_code == 201, c.text
    events = c.json()["events"]
    assert events[-1]["kind"] == "comment" and events[-1]["meta"]["mentions"] == [w.ds_id]

    d = w.act(
        rid,
        "deliver",
        links=[{"kind": "project", "id": setup["project_id"]}],
        note="Model is in the project",
    )
    assert d.status_code == 200, d.text
    done = d.json()
    assert done["status"] == "delivered" and done["delivered_at"]
    assert done["deliverables"][0]["kind"] == "project"

    # the lineage shows the question's context and the answer
    from sqlalchemy import select

    from pycaret_server.db import Lineage
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        edges = {
            (e.source_kind, e.target_kind, e.relation) for e in db.scalars(select(Lineage)).all()
        }
    assert ("query", "data_request", "asked_in") in edges
    assert ("data_request", "project", "answered_by") in edges
    assert ("query", "dataset_version", "materialized_as") in edges

    # a delivered request can be reopened by its requester
    assert (
        w.client.post(f"{API}/workspaces/{w.ws}/requests/{rid}/reopen", headers=w.analyst).json()[
            "status"
        ]
        == "open"
    )


def test_list_filters_and_counts(w: World) -> None:
    a = w.ask(title="Alpha").json()
    w.ask(title="Beta", priority="urgent", headers=w.other)
    w.act(a["id"], "decline", reason="Out of scope")
    base = f"{API}/workspaces/{w.ws}/requests"
    allr = w.client.get(base, headers=w.dsci).json()
    assert allr["total"] == 2 and allr["counts"]["declined"] == 1 and allr["counts"]["open"] == 1
    assert allr["usage"]["open"] == 1
    mine = w.client.get(base, headers=w.analyst, params={"mine": "asked"}).json()
    assert [r["title"] for r in mine["items"]] == ["Alpha"]
    assert w.client.get(base, headers=w.dsci, params={"status": "open"}).json()["total"] == 1
    assert w.client.get(base, headers=w.dsci, params={"q": "beta"}).json()["total"] == 1
    assert w.client.get(base, headers=w.dsci, params={"priority": "urgent"}).json()["total"] == 1


def test_who_may_do_what(w: World) -> None:
    rid = w.ask().json()["id"]
    # a viewer cannot ask; an analyst cannot triage
    assert w.ask(headers=w.viewer).status_code == 403
    assert w.act(rid, "accept", headers=w.analyst).status_code == 403
    assert w.act(rid, "decline", headers=w.analyst, reason="no").status_code == 403
    assert w.act(rid, "deliver", headers=w.analyst, note="x").status_code == 403
    # a colleague cannot cancel somebody else's request; the requester and an admin can
    assert w.act(rid, "cancel", headers=w.other).json()["code"] == "request_not_yours"
    assert w.act(rid, "cancel", headers=w.analyst).json()["status"] == "cancelled"
    assert w.act(rid, "reopen", headers=w.analyst).json()["status"] == "open"
    assert w.act(rid, "cancel", headers=w.admin).json()["status"] == "cancelled"
    # a viewer may comment (comment.write is a read-tier permission)
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/requests/{rid}/comments", headers=w.viewer, json={"body": "+1"}
    )
    assert r.status_code == 201
    # another workspace cannot see it
    from test_security_datasources import _other_tenant

    _ws2, h2 = _other_tenant(w.client)
    assert w.client.get(f"{API}/workspaces/{w.ws}/requests/{rid}", headers=h2).status_code == 403


def test_transitions_are_checked(w: World) -> None:
    rid = w.ask().json()["id"]
    r = w.act(rid, "start")
    assert r.status_code == 409 and r.json()["code"] == "request_transition_invalid"
    assert w.act(rid, "decline", reason="").status_code == 422
    assert w.act(rid, "deliver", note="").json()["code"] in {
        "request_transition_invalid",
        "request_deliver_needs_link",
    }
    assert w.act(rid, "accept", create_project=False, materialize=False).status_code == 200
    again = w.act(rid, "accept")
    assert again.status_code == 409
    nolink = w.act(rid, "deliver")
    assert nolink.status_code == 422 and nolink.json()["code"] == "request_deliver_needs_link"
    bad = w.act(rid, "links", links=[{"kind": "project", "id": "nope"}])
    assert bad.status_code == 422 and bad.json()["code"] == "request_link_not_found"
    kind = w.act(rid, "links", links=[{"kind": "bogus", "id": "x"}])
    assert kind.json()["code"] == "request_link_kind_invalid"


def test_links_are_verified_and_can_be_removed(w: World) -> None:
    rid = w.ask().json()["id"]
    w.act(rid, "accept", create_project=False, materialize=False)
    ok = w.act(rid, "links", links=[{"kind": "data_source", "id": w.ds}])
    assert ok.status_code == 200 and ok.json()["deliverables"][0]["name"] == "sales"
    gone = w.client.delete(
        f"{API}/workspaces/{w.ws}/requests/{rid}/links/data_source/{w.ds}", headers=w.dsci
    )
    assert gone.status_code == 200 and gone.json()["deliverables"] == []
    again = w.client.delete(
        f"{API}/workspaces/{w.ws}/requests/{rid}/links/data_source/{w.ds}", headers=w.dsci
    )
    assert again.json()["code"] == "request_link_absent"


def test_context_must_exist_in_the_workspace(w: World) -> None:
    r = w.ask(context_kind="query", context_id="not-a-query")
    assert r.status_code == 422 and r.json()["code"] == "request_context_not_found"
    r = w.ask(context_kind="pivot", context_id="nope")
    assert r.json()["code"] == "request_context_not_found"
    ok = w.ask(context_kind="dataset", context_id=w.ds)
    assert ok.status_code == 201 and ok.json()["context"]["name"] == "sales"
    q = w.ask(context_kind="question", context={"text": "How many units?", "data_source_id": w.ds})
    assert q.status_code == 201 and q.json()["context"]["snapshot"]["data_source_id"] == w.ds


def test_assignee_must_be_able_to_work_on_models(w: World) -> None:
    bad = w.ask(assignee_id=w.other_id)
    assert bad.status_code == 422 and bad.json()["code"] == "request_assignee_invalid"
    ok = w.ask(assignee_id=w.ds_id)
    assert ok.status_code == 201 and ok.json()["assignee"]["id"] == w.ds_id
    users = w.client.get(f"{API}/workspaces/{w.ws}/requests/triage-users", headers=w.analyst).json()
    assert w.ds_id in {u["id"] for u in users} and w.analyst_id not in {u["id"] for u in users}


def test_open_requests_are_an_evaluation_cap(w: World, monkeypatch) -> None:
    from pycaret_server.requests import limits

    monkeypatch.setattr(
        limits, "_cap", lambda db, ws, attr: 2 if attr == "max_open_requests" else None
    )
    assert w.ask(title="1").status_code == 201
    rid = w.ask(title="2").json()["id"]
    r = w.ask(title="3")
    assert r.status_code == 402 and r.json()["code"] == "request_limit_reached"
    w.act(rid, "decline", reason="not now")
    assert w.ask(title="3").status_code == 201


def test_brief_save_and_advisory_draft(w: World) -> None:
    rid = w.ask().json()["id"]
    w.act(rid, "accept", create_project=False, materialize=False)
    saved = w.client.put(
        f"{API}/workspaces/{w.ws}/requests/{rid}/brief",
        headers=w.dsci,
        json={"brief": "Plan: churn model", "by": "human"},
    )
    assert saved.json()["brief"] == "Plan: churn model" and saved.json()["brief_by"] == "human"
    # no model is configured: the draft is the template, and nothing is stored
    d = w.client.post(f"{API}/llm/workspaces/{w.ws}/requests/{rid}/brief-draft", headers=w.dsci)
    assert d.status_code == 200, d.text
    assert d.json()["source"] == "template" and "Which regions are slowing" in d.json()["brief"]
    assert (
        w.client.get(f"{API}/workspaces/{w.ws}/requests/{rid}", headers=w.dsci).json()["brief"]
        == "Plan: churn model"
    )
    assert (
        w.client.post(
            f"{API}/llm/workspaces/{w.ws}/requests/{rid}/brief-draft", headers=w.analyst
        ).status_code
        == 403
    )


def test_accept_reports_a_failed_materialisation_without_failing(w: World, monkeypatch) -> None:
    q = w.query()
    rid = w.ask(context_kind="query", context_id=q["id"]).json()["id"]
    from pycaret_server.requests import materialize

    def boom(*a, **k):
        from fastapi import status

        from pycaret_server.errors import ApiError

        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "materialize_empty", "x")

    monkeypatch.setattr(materialize, "_run_source", boom)
    a = w.act(rid, "accept")
    assert a.status_code == 200, a.text
    body = a.json()
    assert body["request"]["status"] == "accepted"
    assert body["setup"]["materialize_error"]["code"] == "materialize_empty"


# ------------------------------------------------------------------------ materialise


def _recipe(w: World, kind: str, source_id: str, **over) -> dict:
    path = "queries/saved" if kind == "query" else "pivots"
    body = {"frequency": "off"}
    body.update(over)
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/{path}/{source_id}/materialize", headers=w.dsci, json=body
    )
    assert r.status_code == 201, r.text
    return r.json()


def _versions(w: World, mat_id: str) -> list[dict]:
    return w.client.get(
        f"{API}/workspaces/{w.ws}/materializations/{mat_id}/versions", headers=w.dsci
    ).json()["items"]


def test_a_saved_query_becomes_a_versioned_dataset(w: World) -> None:
    q = w.query()
    m = _recipe(w, "query", q["id"], name="Units by region")
    assert (
        m["outcome"]["status"] == "ok"
        and m["outcome"]["version"] == 1
        and m["outcome"]["rows"] == 3
    )
    assert m["data_source"]["name"] == "Units by region" and m["owner"]["name"] == "dani"
    # same data: no new version
    again = w.client.post(
        f"{API}/workspaces/{w.ws}/materializations/{m['id']}/run", headers=w.dsci
    ).json()
    assert again["outcome"]["status"] == "unchanged" and again["outcome"]["version"] == 1
    assert len(_versions(w, m["id"])) == 1
    # other parameters: a new immutable version, linked to its parent
    patched = w.client.patch(
        f"{API}/workspaces/{w.ws}/materializations/{m['id']}",
        headers=w.dsci,
        json={"params": {"m": 2}},
    )
    assert patched.status_code == 200
    run = w.client.post(
        f"{API}/workspaces/{w.ws}/materializations/{m['id']}/run", headers=w.dsci
    ).json()
    assert (
        run["outcome"]["status"] == "ok"
        and run["outcome"]["version"] == 2
        and run["outcome"]["rows"] == 2
    )
    vs = _versions(w, m["id"])
    assert [v["version"] for v in vs] == [2, 1] and vs[0]["parent_id"] == vs[1]["id"]
    assert run["last"]["status"] == "ok" and run["run_count"] == 3
    # the dataset reads like any other: the CSV holds the latest version
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage import get_object_store

    with sess_mod.session_factory() as db:
        ds = db.get(DataSource, m["data_source"]["id"])
        frame = pd.read_csv(io.BytesIO(get_object_store().get_bytes(ds.config["path"])))
    assert list(frame.columns) == ["region", "u"]
    assert frame.set_index("region")["u"].to_dict() == {"east": 4, "north": 3}


def test_a_saved_pivot_becomes_a_dataset_too(w: World) -> None:
    p = w.pivot()
    m = _recipe(w, "pivot", p["id"])
    assert m["outcome"]["status"] == "ok" and m["outcome"]["rows"] == 3
    assert m["source"] == {"kind": "pivot", "id": p["id"], "name": "units by region"}
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage import get_object_store

    with sess_mod.session_factory() as db:
        ds = db.get(DataSource, m["data_source"]["id"])
        frame = pd.read_csv(io.BytesIO(get_object_store().get_bytes(ds.config["path"])))
    assert list(frame.columns) == ["region", "units"]
    assert frame.set_index("region")["units"].to_dict() == {"east": 4, "north": 4, "south": 2}


def test_lineage_links_source_and_version(w: World) -> None:
    q = w.query()
    m = _recipe(w, "query", q["id"])
    from sqlalchemy import select

    from pycaret_server.db import Lineage
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        edges = db.scalars(select(Lineage).where(Lineage.target_kind == "dataset_version")).all()
        got = {(e.source_kind, e.source_id, e.relation) for e in edges}
        assert ("query", q["id"], "materialized_as") in got
        assert ("data_source", w.ds, "derived_into") in got
        assert all(e.workspace_id == w.ws for e in edges)
    assert m["outcome"]["version"] == 1


def test_a_name_is_unique_and_an_empty_result_is_a_valid_version(w: World) -> None:
    q = w.query()
    _recipe(w, "query", q["id"], name="Kept")
    dup = w.client.post(
        f"{API}/workspaces/{w.ws}/queries/saved/{q['id']}/materialize",
        headers=w.dsci,
        json={"name": "Kept"},
    )
    assert dup.status_code == 409 and dup.json()["code"] == "materialization_name_taken"
    bad = w.query(name="empty", sql="SELECT region FROM data WHERE units > 999")
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/queries/saved/{bad['id']}/materialize",
        headers=w.dsci,
        json={"name": "Nothing"},
    )
    # an empty result still has columns, so it is a valid (empty) version
    assert r.status_code == 201 and r.json()["outcome"]["rows"] == 0
    listing = w.client.get(f"{API}/workspaces/{w.ws}/materializations", headers=w.dsci).json()
    assert listing["usage"]["used"] == 2


def test_materialisation_caps(w: World, monkeypatch) -> None:
    from pycaret_server.requests import limits

    caps = {"max_materializations": 1, "max_materialize_rows": 2}
    monkeypatch.setattr(limits, "_cap", lambda db, ws, attr: caps.get(attr))
    q = w.query()
    m = _recipe(w, "query", q["id"], name="One")
    assert m["outcome"]["rows"] == 2 and m["outcome"]["truncated"] is True
    assert _versions(w, m["id"])[0]["truncated"] is True
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/queries/saved/{q['id']}/materialize",
        headers=w.dsci,
        json={"name": "Two"},
    )
    assert r.status_code == 402 and r.json()["code"] == "materialization_limit_reached"


def test_only_writers_materialise_and_only_the_owner_edits(w: World) -> None:
    q = w.query()
    deny = w.client.post(
        f"{API}/workspaces/{w.ws}/queries/saved/{q['id']}/materialize", headers=w.viewer, json={}
    )
    assert deny.status_code == 403
    m = _recipe(w, "query", q["id"])
    other = _user("eve@example.com", w.ws, "data_scientist")[1]
    patch = w.client.patch(
        f"{API}/workspaces/{w.ws}/materializations/{m['id']}", headers=other, json={"name": "x"}
    )
    assert patch.status_code == 403 and patch.json()["code"] == "materialization_owner_only"
    assert (
        w.client.patch(
            f"{API}/workspaces/{w.ws}/materializations/{m['id']}",
            headers=w.admin,
            json={"name": "x"},
        ).status_code
        == 200
    )
    took = w.client.post(
        f"{API}/workspaces/{w.ws}/materializations/{m['id']}/take-over", headers=other
    )
    assert took.status_code == 200 and took.json()["owner"]["name"] == "eve"
    # the dataset's own data stays; deleting the recipe keeps it
    ds_id = m["data_source"]["id"]
    assert (
        w.client.delete(
            f"{API}/workspaces/{w.ws}/materializations/{m['id']}", headers=w.admin
        ).status_code
        == 204
    )
    assert w.client.get(f"{API}/data-sources/{ds_id}", headers=w.admin).status_code == 200


# -------------------------------------------------------------------- row security


def _policy(w: World, column: str = "region") -> None:
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/rls/policies",
        headers=w.admin,
        json={
            "name": "by region",
            "target_kind": "data_source",
            "target_id": w.ds,
            "column": column,
            "op": "in",
            "value_source": {"attr": "region"},
            "subjects": [{"type": "role", "id": "viewer"}],
        },
    )
    assert r.status_code == 201, r.text


def test_the_dataset_inherits_the_sources_row_security(w: World) -> None:
    _policy(w)
    q = w.query(name="with region")
    m = _recipe(w, "query", q["id"])
    from sqlalchemy import select

    from pycaret_server.db import RlsPolicy
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        copies = db.scalars(
            select(RlsPolicy).where(RlsPolicy.target_id == m["data_source"]["id"])
        ).all()
        assert (
            len(copies) == 1
            and copies[0].column == "region"
            and copies[0].subjects == [{"type": "role", "id": "viewer"}]
        )
    # running again does not duplicate the policy
    w.client.post(f"{API}/workspaces/{w.ws}/materializations/{m['id']}/run", headers=w.dsci)
    with sess_mod.session_factory() as db:
        assert (
            len(
                db.scalars(
                    select(RlsPolicy).where(RlsPolicy.target_id == m["data_source"]["id"])
                ).all()
            )
            == 1
        )


def test_a_result_without_the_protected_column_is_refused(w: World) -> None:
    _policy(w)
    q = w.query(name="no region", sql="SELECT SUM(units) AS u FROM data")
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/queries/saved/{q['id']}/materialize",
        headers=w.dsci,
        json={"name": "Totals"},
    )
    assert r.status_code == 422 and r.json()["code"] == "materialize_rls_column_missing"
    assert r.json()["params"]["column"] == "region"
    listing = w.client.get(f"{API}/workspaces/{w.ws}/materializations", headers=w.dsci).json()
    assert listing["items"] == []


# --------------------------------------------------------------------------- schedule


def test_a_schedule_runs_as_the_owner_and_stops_when_the_owner_loses_access(w: World) -> None:
    q = w.query()
    m = _recipe(w, "query", q["id"], frequency="daily", hour=4)
    assert (
        m["schedule"]["frequency"] == "daily"
        and m["schedule"]["enabled"]
        and m["schedule"]["next_run_at"]
    )
    from sqlalchemy import select

    from pycaret_server.db import ScheduledJob, WorkspaceMember
    from pycaret_server.db import session as sess_mod
    from pycaret_server.requests import jobs

    with sess_mod.session_factory() as db:
        job = db.scalar(select(ScheduledJob).where(ScheduledJob.kind == "materialize"))
        assert job is not None and job.target_id == m["id"] and "cron" in job.schedule
        job_id = job.id
    jobs.run_scheduled(job_id)
    with sess_mod.session_factory() as db:
        assert db.get(ScheduledJob, job_id).last_status == "ok"
    w.client.patch(
        f"{API}/workspaces/{w.ws}/materializations/{m['id']}",
        headers=w.dsci,
        json={"params": {"m": 2}},
    )
    jobs.run_scheduled(job_id)
    assert [v["version"] for v in _versions(w, m["id"])] == [2, 1]
    # the owner is demoted to a read-only role: the next tick records the failure and writes nothing
    with sess_mod.session_factory() as db:
        mem = db.scalar(select(WorkspaceMember).where(WorkspaceMember.user_id == w.ds_id))
        mem.role = "viewer"
        db.commit()
    w.client.patch(
        f"{API}/workspaces/{w.ws}/materializations/{m['id']}",
        headers=w.admin,
        json={"params": {"m": 3}},
    )
    jobs.run_scheduled(job_id)
    with sess_mod.session_factory() as db:
        job = db.get(ScheduledJob, job_id)
        assert job.last_status == "error" and "materialize_owner_not_allowed" in job.last_error
    assert [v["version"] for v in _versions(w, m["id"])] == [2, 1]
    got = w.client.get(
        f"{API}/workspaces/{w.ws}/materializations/{m['id']}", headers=w.admin
    ).json()
    assert (
        got["last"]["status"] == "error"
        and got["last"]["error_code"] == "materialize_owner_not_allowed"
    )


def test_turning_the_schedule_off_and_deleting_the_recipe(w: World) -> None:
    q = w.query()
    m = _recipe(w, "query", q["id"], frequency="hourly")
    off = w.client.put(
        f"{API}/workspaces/{w.ws}/materializations/{m['id']}/schedule",
        headers=w.dsci,
        json={"frequency": "off"},
    )
    assert off.status_code == 200 and off.json()["schedule"]["enabled"] is False
    from sqlalchemy import select

    from pycaret_server.db import ScheduledJob
    from pycaret_server.db import session as sess_mod

    w.client.put(
        f"{API}/workspaces/{w.ws}/materializations/{m['id']}/schedule",
        headers=w.dsci,
        json={"frequency": "weekly", "weekday": 2, "hour": 5},
    )
    assert (
        w.client.delete(
            f"{API}/workspaces/{w.ws}/materializations/{m['id']}", headers=w.dsci
        ).status_code
        == 204
    )
    with sess_mod.session_factory() as db:
        assert db.scalar(select(ScheduledJob).where(ScheduledJob.kind == "materialize")) is None


def test_a_breaking_column_change_holds_a_scheduled_version(w: World) -> None:
    q = w.query()
    m = _recipe(w, "query", q["id"], frequency="daily")
    from sqlalchemy import select

    from pycaret_server.db import SavedQuery, ScheduledJob
    from pycaret_server.db import session as sess_mod
    from pycaret_server.requests import jobs

    with sess_mod.session_factory() as db:
        sq = db.get(SavedQuery, q["id"])
        sq.sql_text = "SELECT region, SUM(price) AS total_price FROM data GROUP BY region"
        sq.parameters = []
        db.commit()
        job_id = db.scalar(select(ScheduledJob.id).where(ScheduledJob.kind == "materialize"))
    jobs.run_scheduled(job_id)
    vs = _versions(w, m["id"])
    assert vs[0]["version"] == 2 and vs[0]["status"] == "held"


# ----------------------------------------------------------------------------- units


def test_pivot_result_flattens_to_a_table() -> None:
    from pycaret_server.requests.materialize import pivot_frame

    result = {
        "row_dims": [{"label": "region", "column": "region", "kind": "category"}],
        "header_levels": [
            [
                {"label": "A", "span": 2},
                {"label": "B", "span": 2},
                {"label": "Total", "span": 2, "total": True},
            ],
            [
                {"label": "units", "span": 1, "measure": True},
                {"label": "price", "span": 1, "measure": True},
            ]
            * 3,
        ],
        "leaves": [
            {"measure": m, "total": t} for t in (False, False, True) for m in ("units", "price")
        ],
        "rows": [
            {"type": "data", "keys": ["north"], "cells": [1, 2, 3, 4, 5, 6]},
            {"type": "subtotal", "keys": ["north"], "cells": [9, 9, 9, 9, 9, 9]},
            {"type": "data", "keys": ["south"], "cells": [7, 8, 9, 10, 11, 12]},
            {"type": "total", "keys": [], "cells": [0, 0, 0, 0, 0, 0]},
        ],
    }
    df = pivot_frame(result)
    assert list(df.columns) == ["region", "A / units", "A / price", "B / units", "B / price"]
    assert df.values.tolist() == [["north", 1, 2, 3, 4], ["south", 7, 8, 9, 10]]


def test_pivot_frame_without_column_dimensions_and_with_duplicates() -> None:
    from pycaret_server.requests.materialize import pivot_frame

    result = {
        "row_dims": [{"label": "x"}, {"label": "x"}],
        "header_levels": [[{"label": "n", "span": 1, "measure": True}]],
        "leaves": [{"measure": "n", "total": False}],
        "rows": [{"type": "data", "keys": ["a", "b"], "cells": [5]}],
    }
    df = pivot_frame(result)
    assert list(df.columns) == ["x", "x_2", "n"] and df.values.tolist() == [["a", "b", 5]]


def test_mentions_and_template_brief_are_plain_functions(w: World) -> None:
    from pycaret_server.db import session as sess_mod
    from pycaret_server.requests import service

    with sess_mod.session_factory() as db:
        assert service.mentions(db, w.ws, "hi @dani and @nobody, bob@example.com") == [w.ds_id]
        assert service.mentions(db, w.ws, "no mentions") == []


def test_every_new_route_is_classified_not_a_fallback(client) -> None:  # noqa: ARG001
    from fastapi.routing import APIRoute

    from pycaret_server import authz
    from pycaret_server.app import create_app

    seen: dict[tuple[str, str], str | None] = {}
    for route in create_app().routes:
        if not isinstance(route, APIRoute):
            continue
        if "/requests" not in route.path and "/materializ" not in route.path:
            continue
        for method in route.methods - {"HEAD"}:
            perm, source = authz.classify(method, route.path, list(route.tags or []))
            assert source != "fallback", (method, route.path)
            seen[(method, route.path)] = perm
    assert len(seen) >= 25
    base = "/api/v1/workspaces/{workspace_id}/requests"
    assert seen[("POST", base)] == "analysis.write"
    assert seen[("POST", base + "/{request_id}/accept")] == "experiment.write"
    assert seen[("POST", base + "/{request_id}/comments")] == "comment.write"
    assert seen[("GET", base)] == "workspace.read"
    assert (
        seen[("POST", "/api/v1/workspaces/{workspace_id}/queries/saved/{query_id}/materialize")]
        == "data.write"
    )
    assert (
        seen[("PUT", "/api/v1/workspaces/{workspace_id}/materializations/{mat_id}/schedule")]
        == "schedule.manage"
    )
