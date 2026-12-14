"""SQL editor over HTTP: runs on uploads and connections, security, saved queries, caps."""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from test_security_datasources import _admin, _insert_ds, _other_tenant, _user, _ws
from test_security_datasources import client as _client_fixture

client = _client_fixture

CSV = b"region,units,price\nnorth,1,1.5\nsouth,2,2.5\nnorth,3,3.5\neast,4,4.5\n"


def _upload(client: TestClient, h: dict, ws: str, name: str = "sales", body: bytes = CSV) -> str:
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/upload",
        headers=h,
        data={"name": name},
        files={"file": ("sales.csv", io.BytesIO(body), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _run(client, h, ws, **body):
    return client.post(f"/api/v1/workspaces/{ws}/queries/run", headers=h, json=body)


class FakeDriver:
    calls: list[dict] = []

    def introspect(self, *, config, secret_value, sample_rows=20):
        from pycaret_server.datasources.base import SchemaDescription

        type(self).calls.append({"config": dict(config), "sample_rows": sample_rows})
        rows = [{"id": i, "name": f"n{i}", "score": float("nan") if i == 2 else i / 2} for i in range(sample_rows)]
        return SchemaDescription(
            columns=[
                {"name": "id", "dtype": "int64"},
                {"name": "name", "dtype": "object"},
                {"name": "score", "dtype": "float64"},
            ],
            row_count=None,
            byte_count=None,
            sample_rows=rows,
        )

    def list_tables(self, *, config, secret_value):
        return [f"public.t{i}" for i in range(3)]


@pytest.fixture
def conn(client, monkeypatch):
    from pycaret_server.api import queries as q
    from pycaret_server.db import Connection, Workspace
    from pycaret_server.db import session as sess_mod

    FakeDriver.calls = []
    monkeypatch.setattr(q, "get_driver", lambda _k: FakeDriver())
    h = _admin(client)
    ws = _ws(client, h)
    with sess_mod.session_factory() as db:
        c = Connection(
            workspace_id=ws,
            name="warehouse",
            kind="postgres",
            config={"host": "db.example.com", "database": "d", "query": "DROP TABLE x", "table": "zzz", "_no_count": False},
            created_by=db.get(Workspace, ws).created_by,
        )
        db.add(c)
        db.commit()
        return h, ws, c.id


# ------------------------------------------------------------------ upload runs


def test_run_on_an_upload(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = _run(client, h, ws, data_source_id=ds, sql="SELECT region, SUM(units) AS u FROM data GROUP BY region ORDER BY region")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["columns"] == [{"name": "region", "type": "text"}, {"name": "u", "type": "integer"}]
    assert b["rows"] == [["east", 4], ["north", 4], ["south", 2]]
    assert b["truncated"] is False and b["row_count"] == 3
    assert isinstance(b["elapsed_ms"], int) and b["source"]["kind"] == "upload" and b["source"]["table"] == "data"


def test_row_limit_truncates(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    b = _run(client, h, ws, data_source_id=ds, sql="SELECT * FROM data", limit=2).json()
    assert len(b["rows"]) == 2 and b["truncated"] is True and b["row_limit"] == 2


def test_plan_row_cap_applies(client, monkeypatch):
    from pycaret_server.queries import limits

    monkeypatch.setattr(limits, "_cap", lambda db, ws, attr: 3 if attr == "max_query_rows" else None)
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    b = _run(client, h, ws, data_source_id=ds, sql="SELECT * FROM data", limit=1000).json()
    assert b["row_limit"] == 3 and len(b["rows"]) == 3 and b["truncated"] is True


def test_upload_parameters_are_bound_and_injection_is_inert(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    defs = [{"name": "region", "type": "text"}, {"name": "min_units", "type": "integer", "default": 0}]
    ok = _run(client, h, ws, data_source_id=ds, sql="SELECT COUNT(*) AS c FROM data WHERE region = :region AND units > :min_units",
              parameters=defs, params={"region": "north"})
    assert ok.json()["rows"] == [[2]]
    for payload in ("north' OR '1'='1", "'; DROP TABLE data; --", "x\" OR 1=1 --"):
        r = _run(client, h, ws, data_source_id=ds, sql="SELECT * FROM data WHERE region = :region", parameters=defs, params={"region": payload})
        assert r.status_code == 200 and r.json()["rows"] == []
    bad = _run(client, h, ws, data_source_id=ds, sql="SELECT * FROM data WHERE units > :min_units", parameters=defs,
               params={"min_units": "1 OR 1=1", "region": "x"})
    assert bad.status_code == 422 and bad.json()["code"] == "query_param_invalid"
    assert _run(client, h, ws, data_source_id=ds, sql="SELECT COUNT(*) FROM data").json()["rows"] == [[4]]


@pytest.mark.parametrize(
    ("sql", "code"),
    [
        ("DROP TABLE data", "query_not_select"),
        ("DELETE FROM data", "query_not_select"),
        ("UPDATE data SET units = 1", "query_not_select"),
        ("INSERT INTO data VALUES (1,2,3)", "query_not_select"),
        ("PRAGMA table_info(data)", "query_not_select"),
        ("SELECT 1; SELECT 2", "query_multiple_statements"),
        ("SELECT * FROM data; DROP TABLE data", "query_multiple_statements"),
        ("WITH x AS (SELECT 1) DELETE FROM data", "sql_forbidden_keyword"),
        ("SELECT * FROM data -- comment", "sql_comments_not_allowed"),
        ("SELECT * FROM sqlite_master", "query_rejected"),
        ("", "sql_query_empty"),
    ],
)
def test_only_single_selects_run_on_uploads(client, sql, code):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = _run(client, h, ws, data_source_id=ds, sql=sql) if sql else _run(client, h, ws, data_source_id=ds, sql="  ")
    assert r.status_code == 422, r.text
    assert r.json()["code"] == code, r.text


def test_undeclared_parameter_and_unknown_value(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = _run(client, h, ws, data_source_id=ds, sql="SELECT * FROM data WHERE units > :n")
    assert r.json()["code"] == "query_param_undeclared"
    r = _run(client, h, ws, data_source_id=ds, sql="SELECT 1", params={"ghost": 1})
    assert r.json()["code"] == "query_param_unknown"
    r = _run(client, h, ws, data_source_id=ds, sql="SELECT :n AS n", parameters=[{"name": "n", "type": "integer"}])
    assert r.json()["code"] == "query_param_missing"


def test_source_is_required_exactly_once(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    assert _run(client, h, ws, sql="SELECT 1").json()["code"] == "query_source_invalid"
    assert _run(client, h, ws, sql="SELECT 1", data_source_id=ds, connection_id="x").json()["code"] == "query_source_invalid"
    r = _run(client, h, ws, data_source_id=ds, sql="SELECT 1", spec={"table": "data"})
    assert r.json()["code"] == "query_text_required"


def test_visual_run_on_upload_and_compile(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    spec = {
        "table": "data",
        "aggregates": [{"fn": "sum", "column": "units", "as": "u"}],
        "group_by": ["region"],
        "filters": [{"column": "units", "op": "gte", "value": {"param": "m"}}],
        "order_by": [{"by": "u", "direction": "desc"}],
        "limit": 10,
    }
    defs = [{"name": "m", "type": "integer", "default": 2}]
    r = _run(client, h, ws, data_source_id=ds, spec=spec, parameters=defs)
    assert r.status_code == 200, r.text
    assert r.json()["rows"] == [["east", 4], ["north", 3], ["south", 2]] and r.json()["mode"] == "visual"
    c = client.post(f"/api/v1/workspaces/{ws}/queries/compile", headers=h, json={"data_source_id": ds, "spec": spec, "parameters": defs})
    assert c.status_code == 200 and c.json()["sql"].startswith('SELECT "region", SUM("units") AS "u" FROM "data"')
    bad = client.post(f"/api/v1/workspaces/{ws}/queries/compile", headers=h, json={"data_source_id": ds, "spec": {"table": "x", "zzz": 1}})
    assert bad.status_code == 422 and bad.json()["code"] == "query_spec_invalid"


def test_schema_of_an_upload(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = client.get(f"/api/v1/workspaces/{ws}/queries/schema", headers=h, params={"data_source_id": ds})
    assert r.status_code == 200, r.text
    t = r.json()["tables"][0]
    assert t["name"] == "data"
    assert [(c["name"], c["type"]) for c in t["columns"]] == [("region", "text"), ("units", "integer"), ("price", "number")]


def test_other_workspace_cannot_use_my_upload(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    ws_b, hb = _other_tenant(client)
    assert _run(client, hb, ws_b, data_source_id=ds, sql="SELECT 1").status_code == 404
    assert _run(client, hb, ws, data_source_id=ds, sql="SELECT 1").status_code == 403


# ----------------------------------------------------------------- connections


def test_connection_run_goes_through_the_guarded_driver(client, conn):
    h, ws, cid = conn
    r = _run(client, h, ws, connection_id=cid, sql="SELECT id, name, score FROM t WHERE id > :n",
             parameters=[{"name": "n", "type": "integer"}], params={"n": "7"}, limit=4)
    assert r.status_code == 200, r.text
    b = r.json()
    assert [c["type"] for c in b["columns"]] == ["integer", "text", "number"]
    assert len(b["rows"]) == 4 and b["truncated"] is True and b["rows"][2][2] is None  # NaN -> null
    call = FakeDriver.calls[-1]
    assert call["sample_rows"] == 5  # limit + 1 to know it was cut
    cfg = call["config"]
    assert cfg["query"] == "SELECT id, name, score FROM t WHERE id > 7"
    assert cfg["_no_count"] is True and "table" not in cfg


def test_connection_injection_is_rendered_as_one_literal(client, conn):
    h, ws, cid = conn
    payload = "x'; DROP TABLE users; --"
    r = _run(client, h, ws, connection_id=cid, sql="SELECT * FROM t WHERE name = :p",
             parameters=[{"name": "p", "type": "text"}], params={"p": payload})
    assert r.status_code == 200, r.text
    q = FakeDriver.calls[-1]["config"]["query"]
    assert q == "SELECT * FROM t WHERE name = 'x''; DROP TABLE users; --'"
    # number parameters never accept text
    r = _run(client, h, ws, connection_id=cid, sql="SELECT * FROM t WHERE id = :p",
             parameters=[{"name": "p", "type": "integer"}], params={"p": "1; DROP TABLE users"})
    assert r.json()["code"] == "query_param_invalid"
    n_calls = len(FakeDriver.calls)
    r = _run(client, h, ws, connection_id=cid, sql="SELECT 1; DROP TABLE users")
    assert r.json()["code"] == "query_multiple_statements"
    r = _run(client, h, ws, connection_id=cid, sql="DROP TABLE users")
    assert r.json()["code"] == "query_not_select"
    r = _run(client, h, ws, connection_id=cid, sql="SELECT * FROM t; --")
    assert r.status_code == 422
    assert len(FakeDriver.calls) == n_calls  # nothing refused reached the driver


def test_guard_refusals_are_coded_for_connections(client, conn):
    h, ws, cid = conn
    for sql in ("SELECT * FROM t -- x", "WITH a AS (SELECT 1) DELETE FROM t", "SELECT pg_sleep(100)", "SELECT * INTO newt FROM t"):
        r = _run(client, h, ws, connection_id=cid, sql=sql)
        assert r.status_code == 422, (sql, r.text)
        assert r.json()["code"] in ("query_rejected", "query_not_select") or r.json()["code"].startswith("sql_"), (sql, r.json())


def test_connection_driver_errors_are_sanitised(client, conn, monkeypatch):
    from pycaret_server.api import queries as q

    class Boom(FakeDriver):
        def introspect(self, **kw):
            raise RuntimeError("password authentication failed for user admin at 10.0.0.5")

    monkeypatch.setattr(q, "get_driver", lambda _k: Boom())
    h, ws, cid = conn
    r = _run(client, h, ws, connection_id=cid, sql="SELECT 1")
    assert r.status_code == 400
    assert "10.0.0.5" not in r.text and "admin" not in r.text


def test_viewers_cannot_run_on_connections_but_can_on_uploads(client, conn):
    h, ws, cid = conn
    ds = _upload(client, h, ws)
    _uid, hv = _user("viewer@example.com", ws, "viewer")
    assert _run(client, hv, ws, connection_id=cid, sql="SELECT 1").status_code == 403
    assert _run(client, hv, ws, data_source_id=ds, sql="SELECT COUNT(*) FROM data").status_code == 200


def test_connection_schema_and_columns(client, conn):
    h, ws, cid = conn
    r = client.get(f"/api/v1/workspaces/{ws}/queries/schema", headers=h, params={"connection_id": cid})
    assert [t["name"] for t in r.json()["tables"]] == ["public.t0", "public.t1", "public.t2"]
    r = client.get(f"/api/v1/workspaces/{ws}/queries/schema/columns", headers=h, params={"connection_id": cid, "table": "public.t0"})
    assert r.status_code == 200 and [c["name"] for c in r.json()["columns"]] == ["id", "name", "score"]
    assert FakeDriver.calls[-1]["config"]["query"] == 'SELECT * FROM "public"."t0"'
    r = client.get(f"/api/v1/workspaces/{ws}/queries/schema/columns", headers=h, params={"connection_id": cid, "table": 't"; DROP TABLE x'})
    assert r.json()["code"] == "query_table_invalid"


def test_non_sql_connection_is_refused(client):
    from pycaret_server.db import Connection, Workspace
    from pycaret_server.db import session as sess_mod

    h = _admin(client)
    ws = _ws(client, h)
    with sess_mod.session_factory() as db:
        c = Connection(workspace_id=ws, name="bucket", kind="s3", config={}, created_by=db.get(Workspace, ws).created_by)
        db.add(c)
        db.commit()
        cid = c.id
    r = _run(client, h, ws, connection_id=cid, sql="SELECT 1")
    assert r.status_code == 422 and r.json()["code"] == "query_not_supported_for_this_kind"


# --------------------------------------------------------------- saved queries


def _save(client, h, ws, **over):
    body = {"name": "by region", "sql": "SELECT region, SUM(units) AS u FROM data WHERE units > :m GROUP BY region ORDER BY region",
            "parameters": [{"name": "m", "type": "integer", "default": 0, "label": "Minimum units"}]}
    body.update(over)
    return client.post(f"/api/v1/workspaces/{ws}/queries/saved", headers=h, json=body)


def test_saved_query_crud_versions_and_run(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = _save(client, h, ws, data_source_id=ds, note="first")
    assert r.status_code == 201, r.text
    q = r.json()
    assert q["version"] == 1 and q["mode"] == "sql" and q["owner_id"] and q["parameters"][0]["default"] == 0
    base = f"/api/v1/workspaces/{ws}/queries/saved/{q['id']}"

    run = client.post(f"{base}/run", headers=h, json={"params": {"m": 1}})
    assert run.status_code == 200, run.text
    assert run.json()["rows"] == [["east", 4], ["north", 3], ["south", 2]]
    assert run.json()["saved_query"] == {"id": q["id"], "name": "by region", "version": 1}

    # name/description do not make a version, new text does
    p = client.patch(base, headers=h, json={"description": "units by region"})
    assert p.json()["version"] == 1 and p.json()["description"] == "units by region"
    p = client.patch(base, headers=h, json={"sql": "SELECT region FROM data WHERE units > :m", "note": "just regions"})
    assert p.status_code == 200 and p.json()["version"] == 2
    vs = client.get(f"{base}/versions", headers=h).json()
    assert [v["version"] for v in vs["items"]] == [2, 1] and vs["current"] == 2
    old = client.post(f"{base}/run", headers=h, params={"version": 1}, json={"params": {"m": 3}})
    assert old.json()["rows"] == [["east", 4]]
    assert client.get(f"{base}/versions/1", headers=h).json()["sql"].startswith("SELECT region, SUM")
    assert client.get(f"{base}/versions/9", headers=h).json()["code"] == "saved_query_version_not_found"

    # switch to a visual design
    spec = {"table": "data", "columns": [{"name": "region"}], "limit": 5}
    p = client.patch(base, headers=h, json={"spec": spec, "parameters": []})
    assert p.json()["mode"] == "visual" and p.json()["version"] == 3 and p.json()["sql"] is None
    assert client.post(f"{base}/run", headers=h, json={}).json()["row_count"] == 4

    lst = client.get(f"/api/v1/workspaces/{ws}/queries/saved", headers=h, params={"q": "REGION"}).json()
    assert lst["total"] == 1 and "sql" not in lst["items"][0]
    assert client.delete(base, headers=h).status_code == 204
    assert client.get(base, headers=h).json()["code"] == "saved_query_not_found"


def test_saved_query_run_with_bad_parameters(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    q = _save(client, h, ws, data_source_id=ds).json()
    base = f"/api/v1/workspaces/{ws}/queries/saved/{q['id']}"
    assert client.post(f"{base}/run", headers=h, json={"params": {"m": "0 OR 1=1"}}).json()["code"] == "query_param_invalid"
    assert client.post(f"{base}/run", headers=h, json={"params": {"zzz": 1}}).json()["code"] == "query_param_unknown"


def test_saving_validates_the_statement(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    assert _save(client, h, ws, data_source_id=ds, sql="DROP TABLE data", parameters=[]).json()["code"] == "query_not_select"
    assert _save(client, h, ws, data_source_id=ds, sql="SELECT 1; SELECT 2", parameters=[]).json()["code"] == "query_multiple_statements"
    assert _save(client, h, ws, data_source_id=ds, sql="SELECT :x", parameters=[]).json()["code"] == "query_param_undeclared"
    assert _save(client, h, ws).json()["code"] == "query_source_invalid"
    assert _save(client, h, ws, data_source_id=ds, sql=None, spec=None).json()["code"] == "query_text_required"


def test_saved_name_unique_per_workspace(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    assert _save(client, h, ws, data_source_id=ds).status_code == 201
    r = _save(client, h, ws, data_source_id=ds)
    assert r.status_code == 409 and r.json()["code"] == "saved_query_name_taken"


def test_saved_query_limit_is_an_evaluation_cap(client, monkeypatch):
    from pycaret_server.queries import limits

    monkeypatch.setattr(limits, "_cap", lambda db, ws, attr: 2 if attr == "max_saved_queries" else None)
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    for i in range(2):
        assert _save(client, h, ws, data_source_id=ds, name=f"q{i}").status_code == 201
    r = _save(client, h, ws, data_source_id=ds, name="q3")
    assert r.status_code == 402 and r.json()["code"] == "saved_query_limit"
    text = r.text.lower()
    assert "upgrade" not in text and "plan" not in text and "sales" not in text


def test_only_owner_or_admin_edits(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    _a, ha = _user("analyst1@example.com", ws, "data_scientist")
    _b, hb = _user("analyst2@example.com", ws, "data_scientist")
    _v, hv = _user("viewer2@example.com", ws, "viewer")
    q = _save(client, ha, ws, data_source_id=ds, name="mine").json()
    base = f"/api/v1/workspaces/{ws}/queries/saved/{q['id']}"
    assert client.patch(base, headers=hb, json={"description": "x"}).json()["code"] == "saved_query_forbidden"
    assert client.delete(base, headers=hb).status_code == 403
    assert client.get(base, headers=hv).status_code == 200  # members can read
    assert client.patch(base, headers=hv, json={"description": "x"}).status_code == 403
    assert client.patch(base, headers=h, json={"description": "admin edit"}).status_code == 200
    assert client.delete(base, headers=ha).status_code == 204


def test_saved_queries_are_workspace_scoped(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    q = _save(client, h, ws, data_source_id=ds).json()
    ws_b, hb = _other_tenant(client)
    assert client.get(f"/api/v1/workspaces/{ws_b}/queries/saved/{q['id']}", headers=hb).status_code == 404
    assert client.get(f"/api/v1/workspaces/{ws}/queries/saved", headers=hb).status_code == 403
    assert client.get(f"/api/v1/workspaces/{ws_b}/queries/saved", headers=hb).json()["total"] == 0


def test_saved_connection_query_runs_and_survives_source_delete(client, conn):
    h, ws, cid = conn
    r = client.post(
        f"/api/v1/workspaces/{ws}/queries/saved", headers=h,
        json={"name": "pg", "connection_id": cid, "sql": "SELECT * FROM t WHERE id > :n",
              "parameters": [{"name": "n", "type": "integer", "default": 1}]},
    )
    assert r.status_code == 201, r.text
    qid = r.json()["id"]
    assert client.post(f"/api/v1/workspaces/{ws}/queries/saved/{qid}/run", headers=h, json={"limit": 3}).status_code == 200
    assert FakeDriver.calls[-1]["config"]["query"] == "SELECT * FROM t WHERE id > 1"
    assert client.delete(f"/api/v1/workspaces/{ws}/connections/{cid}", headers=h).status_code in (200, 204)
    gone = client.post(f"/api/v1/workspaces/{ws}/queries/saved/{qid}/run", headers=h, json={})
    assert gone.status_code == 409 and gone.json()["code"] == "saved_query_source_missing"


def test_usage_page_lists_saved_queries(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    _save(client, h, ws, data_source_id=ds)
    from pycaret_server.db import session as sess_mod
    from pycaret_server.queries.limits import saved_query_count

    with sess_mod.session_factory() as db:
        assert saved_query_count(db, ws) == 1


def test_openapi_documents_the_queries_tag(client):
    spec = client.get("/openapi.json").json()
    tags = {t["name"]: t.get("description") for t in spec.get("tags", [])}
    assert tags.get("queries")
    used = {t for path in spec["paths"].values() for op in path.values() for t in op.get("tags", [])}
    assert "queries" in used


def test_saved_query_writes_are_blocked_for_demo_accounts():
    from pycaret_server.demo import route_restriction

    base = "/api/v1/workspaces/{workspace_id}/queries/saved"
    assert route_restriction("POST", base)
    assert route_restriction("PATCH", base + "/{query_id}")
    assert route_restriction("DELETE", base + "/{query_id}")
    # Running stays open to demo accounts.
    assert route_restriction("POST", "/api/v1/workspaces/{workspace_id}/queries/run") is None


def test_run_saved_query_is_a_stable_entry_point():
    import inspect

    from pycaret_server.api.queries import run_saved_query

    sig = inspect.signature(run_saved_query)
    assert list(sig.parameters)[:6] == ["db", "user", "request", "workspace_id", "query_id", "params"]
    assert {"limit", "version"} <= set(sig.parameters)
