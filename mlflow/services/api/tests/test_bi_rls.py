"""Viewer row security and embed tokens: a rule cannot be bypassed; tokens expire and check origins."""

from __future__ import annotations

import io
import time

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from test_security_datasources import _admin, _user, _ws
from test_security_datasources import client as _client_fixture

client = _client_fixture
API = "/api/v1"
REGIONS = ["north", "south", "east", "west"]


def _csv() -> bytes:
    n = 80
    df = pd.DataFrame(
        {
            "region": np.array(REGIONS)[np.arange(n) % 4],
            "team": np.array(["a", "b"])[np.arange(n) % 2],
            "units": np.arange(1, n + 1),
        }
    )
    return df.to_csv(index=False).encode()


class World:
    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.admin = _admin(client)
        self.ws = _ws(client, self.admin)
        r = client.post(
            f"{API}/workspaces/{self.ws}/data-sources/upload",
            headers=self.admin,
            data={"name": "sales"},
            files={"file": ("sales.csv", io.BytesIO(_csv()), "text/csv")},
        )
        assert r.status_code == 201, r.text
        self.ds = r.json()["id"]
        self.v1, self.h_v1 = _user("v1@example.com", self.ws, "viewer")
        self.v2, self.h_v2 = _user("v2@example.com", self.ws, "viewer")
        self.v3, self.h_v3 = _user("v3@example.com", self.ws, "viewer")
        self.ed, self.h_ed = _user("ed@example.com", self.ws, "data_scientist")

    def attrs(self, uid: str, **attrs) -> None:
        r = self.client.put(
            f"{API}/workspaces/{self.ws}/rls/attributes/{uid}",
            headers=self.admin,
            json={"attributes": attrs},
        )
        assert r.status_code == 200, r.text

    def policy(self, **over) -> dict:
        body = {
            "name": "by region",
            "target_kind": "data_source",
            "target_id": self.ds,
            "column": "region",
            "op": "in",
            "value_source": {"attr": "region"},
            "subjects": [{"type": "role", "id": "viewer"}],
        }
        body.update(over)
        r = self.client.post(f"{API}/workspaces/{self.ws}/rls/policies", headers=self.admin, json=body)
        assert r.status_code == 201, r.text
        return r.json()

    def run(self, headers, plan, **q):
        return self.client.post(f"{API}/data-sources/{self.ds}/ask/run", headers=headers, json={"plan": plan}, params=q)

    def count_by_region(self, headers, **q):
        plan = {
            "group_by": [{"column": "region"}],
            "aggregations": [{"fn": "count", "as": "n"}],
        }
        return self.run(headers, plan, **q)


@pytest.fixture
def w(client: TestClient) -> World:
    return World(client)


def _regions(resp) -> dict[str, int]:
    assert resp.status_code == 200, resp.text
    r = resp.json()["result"]
    return {row[0]: row[1] for row in r["rows"]}


# ------------------------------------------------------------- enforcement


def test_unprotected_data_is_unchanged(w: World) -> None:
    assert _regions(w.count_by_region(w.h_v1)) == {r: 20 for r in REGIONS}


def test_viewer_sees_only_their_rows_editor_sees_all(w: World) -> None:
    w.policy()
    w.attrs(w.v1, region=["north"])
    w.attrs(w.v2, region=["south", "east"])
    assert _regions(w.count_by_region(w.h_v1)) == {"north": 20}
    assert _regions(w.count_by_region(w.h_v2)) == {"east": 20, "south": 20}
    assert _regions(w.count_by_region(w.h_ed)) == {r: 20 for r in REGIONS}
    assert _regions(w.count_by_region(w.admin)) == {r: 20 for r in REGIONS}


def test_counts_and_schema_do_not_leak_hidden_rows(w: World) -> None:
    w.policy()
    w.attrs(w.v1, region=["north"])
    r = w.run(w.h_v1, {"select": ["region", "units"], "limit": 100}).json()["result"]
    assert r["input_rows"] == 20 and r["matched_rows"] == 20
    assert {row[0] for row in r["rows"]} == {"north"}
    schema = w.client.get(f"{API}/data-sources/{w.ds}/ask/schema", headers=w.h_v1).json()
    cols = {c["name"]: c for c in schema["columns"]}
    assert schema["rows"] == 20
    assert cols["region"]["distinct"] == 1 and cols["region"]["samples"] == ["north"]
    assert cols["units"]["max"] == 77  # north rows are 1, 5, ..., 77: not the hidden 80
    full = w.client.get(f"{API}/data-sources/{w.ds}/ask/schema", headers=w.h_ed).json()
    assert full["rows"] == 80 and {c["name"]: c for c in full["columns"]}["units"]["max"] == 80


def test_schema_cache_is_not_shared_between_viewers(w: World) -> None:
    w.policy()
    w.attrs(w.v1, region=["north"])
    w.attrs(w.v2, region=["south"])
    a = w.client.get(f"{API}/data-sources/{w.ds}/ask/schema", headers=w.h_v1).json()
    b = w.client.get(f"{API}/data-sources/{w.ds}/ask/schema", headers=w.h_v2).json()
    c = w.client.get(f"{API}/data-sources/{w.ds}/ask/schema", headers=w.h_ed).json()
    sa = {x["name"]: x for x in a["columns"]}["region"]["samples"]
    sb = {x["name"]: x for x in b["columns"]}["region"]["samples"]
    assert sa == ["north"] and sb == ["south"] and c["rows"] == 80


def test_filters_cannot_reach_hidden_rows(w: World) -> None:
    w.policy()
    w.attrs(w.v1, region=["north"])
    for flt in (
        {"column": "region", "op": "ne", "value": "north"},
        {"column": "region", "op": "not_in", "value": ["north"]},
    ):
        plan = {"filters": [flt], "aggregations": [{"fn": "count", "as": "n"}]}
        assert w.run(w.h_v1, plan).json()["result"]["rows"][0][0] == 0
    plan = {"filters": [{"column": "region", "op": "eq", "value": "south"}], "aggregations": [{"fn": "count", "as": "n"}]}
    assert w.run(w.h_v1, plan).json()["result"]["rows"][0][0] == 0
    plan = {"filters": [{"column": "region", "op": "in", "value": REGIONS}], "aggregations": [{"fn": "count", "as": "n"}]}
    assert w.run(w.h_v1, plan).json()["result"]["rows"][0][0] == 20


def test_a_plan_cannot_carry_its_own_row_security_key(w: World) -> None:
    w.policy()
    w.attrs(w.v1, region=["north"])
    plan = {"select": ["region"], "row_security": None}
    r = w.run(w.h_v1, plan)
    assert r.status_code == 422
    plan = {"select": ["region"], "row_security": {"clauses": []}}
    assert w.run(w.h_v1, plan).status_code == 422


def test_closed_when_no_policy_matches_or_attribute_missing(w: World) -> None:
    w.policy()  # applies to role viewer
    r = w.count_by_region(w.h_v3)  # viewer without the attribute
    assert r.status_code == 403 and r.json()["code"] == "rls_attribute_missing"
    # a policy for another role only: a viewer matches nothing
    w.policy(name="staff only", subjects=[{"type": "role", "id": "ml_engineer"}])
    first = w.client.get(f"{API}/workspaces/{w.ws}/rls/policies", headers=w.admin).json()[0]
    assert w.client.delete(f"{API}/rls/policies/{first['id']}", headers=w.admin).status_code == 204
    r = w.count_by_region(w.h_v1)
    assert r.status_code == 403 and r.json()["code"] == "rls_no_policy"
    schema = w.client.get(f"{API}/data-sources/{w.ds}/ask/schema", headers=w.h_v1)
    assert schema.status_code == 403


def test_closed_when_the_policy_column_is_missing(w: World) -> None:
    w.policy(column="does_not_exist")
    w.attrs(w.v1, region=["north"])
    r = w.count_by_region(w.h_v1)
    assert r.status_code == 403 and r.json()["code"] == "rls_column_missing"


def test_disabled_policy_unprotects_and_policies_are_additive(w: World) -> None:
    p1 = w.policy()
    w.attrs(w.v1, region=["north"], team=["b"])
    p2 = w.policy(name="by team", column="team", value_source={"attr": "team"})
    got = w.run(w.h_v1, {"select": ["region", "team"], "limit": 100}).json()["result"]["rows"]
    assert {(r[0], r[1]) for r in got} == {("north", "a"), ("south", "b"), ("west", "b")}
    w.client.patch(f"{API}/rls/policies/{p1['id']}", headers=w.admin, json={"enabled": False})
    w.client.patch(f"{API}/rls/policies/{p2['id']}", headers=w.admin, json={"enabled": False})
    assert _regions(w.count_by_region(w.h_v1)) == {r: 20 for r in REGIONS}


def test_eq_with_several_values_is_refused_not_widened(w: World) -> None:
    w.policy(op="eq")
    w.attrs(w.v1, region=["north", "south"])
    r = w.count_by_region(w.h_v1)
    assert r.status_code == 403 and r.json()["code"] == "rls_attribute_missing"


def test_role_user_literal_and_group_subjects(w: World) -> None:
    w.policy(name="by role", column="team", value_source={"literal": ["a"]}, subjects=[{"type": "user", "id": w.v1}])
    assert w.run(w.h_v1, {"select": ["team"], "limit": 100}).json()["result"]["rows"] == [["a"]] * 40
    # the other viewers match nothing: closed
    assert w.count_by_region(w.h_v2).json()["code"] == "rls_no_policy"
    w.policy(name="group", column="region", value_source={"attr": "region"}, subjects=[{"type": "group", "id": "emea"}])
    w.attrs(w.v2, group=["emea"], region=["west"])
    assert _regions(w.count_by_region(w.h_v2)) == {"west": 20}


def test_values_are_data_never_sql_or_code(w: World) -> None:
    w.policy()
    w.attrs(w.v1, region=["north' OR '1'='1", "' OR 1=1 --", "*", ".*"])
    assert _regions(w.count_by_region(w.h_v1)) == {}
    from pycaret_server.bi_security.rowsec import Clause, RowSecurity

    rs = RowSecurity((Clause("region", ("x'); DROP TABLE t;--", "b")),))
    sql, params = rs.sql_predicate(["region"])
    assert "DROP" not in sql and sql == '("region" IN (:rls_0, :rls_1))'
    assert params == {"rls_0": "x'); DROP TABLE t;--", "rls_1": "b"}
    q, p = rs.sql_predicate(["region"], quote="`")
    assert q.startswith("(`region`")
    with pytest.raises(Exception) as e:
        rs.sql_predicate(["other"])
    assert e.value.code == "rls_column_missing"
    evil = RowSecurity((Clause('re"gion', ("a",)),))
    assert evil.sql_predicate()[0].startswith('("re""gion" IN')
    assert RowSecurity((Clause("region", ()),)).sql_predicate()[0] == "(1 = 0)"


def test_secure_sql_wraps_the_query_with_bound_parameters(w: World) -> None:
    from pycaret_server import bi_security
    from pycaret_server.db import session as sess_mod

    w.policy()
    w.attrs(w.v1, region=["north"])
    with sess_mod.session_factory() as db:
        viewer = bi_security.Viewer(w.ws, w.v1, "viewer", {"region": ["north"]}, enforced=True)
        sql, params = bi_security.secure_sql(db, viewer, "data_source", w.ds, "SELECT region, units FROM t;", columns=["region", "units"])
        assert sql == 'SELECT * FROM (SELECT region, units FROM t) AS rls_scope WHERE ("region" IN (:rls_0))'
        assert params == {"rls_0": "north"}
        free = bi_security.Viewer(w.ws, w.ed, "data_scientist", {}, enforced=False)
        assert bi_security.secure_sql(db, free, "data_source", w.ds, "SELECT 1") == ("SELECT 1", {})
        with pytest.raises(Exception) as e:
            bi_security.secure_sql(db, viewer, "data_source", w.ds, "SELECT units FROM t", columns=["units"])
        assert e.value.code == "rls_column_missing"
        df = pd.read_csv(io.BytesIO(_csv()))
        assert set(bi_security.secure_frame(db, viewer, "data_source", w.ds, df)["region"]) == {"north"}
        assert len(df) == 80  # the input is not modified


def test_executor_refuses_a_frame_row_security_was_not_applied_to() -> None:
    from pycaret_server.ask_data import dsl, executor

    df = pd.read_csv(io.BytesIO(_csv()))
    p = executor.prepare(df)
    p.needs_security = True
    plan = dsl.validate_plan({"select": ["region"]}, p.columns)
    with pytest.raises(executor.ExecutionError):
        executor.execute(p, plan, executor.Limits())
    with pytest.raises(executor.ExecutionError):
        executor.column_facts(p)
    ok = executor.restrict(p, None)
    assert executor.execute(ok, plan, executor.Limits()).matched_rows == 80


def test_raw_paths_are_refused_for_protected_data(w: World) -> None:
    assert w.client.get(f"{API}/data-sources/{w.ds}/profile", headers=w.h_v1).status_code == 200
    w.policy()
    w.attrs(w.v1, region=["north"])
    r = w.client.get(f"{API}/data-sources/{w.ds}/profile", headers=w.h_v1)
    assert r.status_code == 403 and r.json()["code"] == "rls_raw_access_denied"
    assert w.client.get(f"{API}/data-sources/{w.ds}/profile", headers=w.h_ed).status_code == 200


def test_policy_validation_and_workspace_scope(w: World) -> None:
    url = f"{API}/workspaces/{w.ws}/rls/policies"
    base = {
        "name": "p", "target_kind": "data_source", "target_id": w.ds, "column": "region", "op": "in",
        "value_source": {"attr": "region"}, "subjects": [{"type": "role", "id": "viewer"}],
    }
    for bad in (
        {"op": "like"}, {"value_source": {"attr": "Bad Key"}}, {"value_source": {"attr": "a", "role": True}},
        {"subjects": []}, {"subjects": [{"type": "everyone", "id": "x"}]}, {"target_kind": "table"},
    ):
        r = w.client.post(url, headers=w.admin, json={**base, **bad})
        assert r.status_code == 422 and r.json()["code"] == "rls_policy_invalid", bad
    assert w.client.post(url, headers=w.admin, json={**base, "target_id": "nope"}).status_code == 404
    # only admins manage; viewers and editors cannot read or write policies
    for h in (w.h_v1, w.h_ed):
        assert w.client.get(url, headers=h).status_code == 403
        assert w.client.post(url, headers=h, json=base).status_code == 403
        assert w.client.put(f"{API}/workspaces/{w.ws}/rls/attributes/{w.v1}", headers=h, json={"attributes": {}}).status_code == 403
    # another workspace's admin cannot touch this one
    from test_security_datasources import _other_tenant

    _ws_b, hb = _other_tenant(w.client)
    p = w.policy()
    assert w.client.delete(f"{API}/rls/policies/{p['id']}", headers=hb).status_code == 403
    assert w.client.get(url, headers=hb).status_code == 403
    assert w.client.post(url, headers=hb, json=base).status_code == 403


def test_attribute_validation(w: World) -> None:
    url = f"{API}/workspaces/{w.ws}/rls/attributes/{w.v1}"
    assert w.client.put(url, headers=w.admin, json={"attributes": {"Bad": ["x"]}}).json()["code"] == "rls_attribute_invalid"
    r = w.client.put(url, headers=w.admin, json={"attributes": {"region": ["a\x01b", "  "]}})
    assert r.status_code == 200, r.text
    assert r.json()["attributes"] == {"region": ["ab"]}
    nobody = w.client.put(f"{API}/workspaces/{w.ws}/rls/attributes/zzz", headers=w.admin, json={"attributes": {}})
    assert nobody.status_code == 404 and nobody.json()["code"] == "rls_user_not_member"
    me = w.client.get(f"{API}/workspaces/{w.ws}/rls/me", headers=w.h_v1).json()
    assert me["enforced"] and me["attributes"] == {"region": ["ab"]}


# ---------------------------------------------------------------- view as


def test_view_as_shows_exactly_what_the_member_sees(w: World) -> None:
    w.policy()
    w.attrs(w.v1, region=["north"])
    assert _regions(w.count_by_region(w.admin, view_as=w.v1)) == {"north": 20}
    # an editor is never filtered, so "view as" shows all their rows, as their own question does
    assert _regions(w.count_by_region(w.admin, view_as=w.ed)) == _regions(w.count_by_region(w.h_ed))
    for h in (w.h_v1, w.h_ed):  # not admins
        r = w.count_by_region(h, view_as=w.v2)
        assert r.status_code == 403 and r.json()["code"] == "workspace_admin_required"
    assert w.count_by_region(w.admin, view_as="nobody").status_code == 404
    s = w.client.get(f"{API}/data-sources/{w.ds}/ask/schema", headers=w.admin, params={"view_as": w.v1}).json()
    assert s["rows"] == 20
    # a view-as run is not stored in the admin's history
    turns = w.client.get(f"{API}/data-sources/{w.ds}/ask/turns", headers=w.admin).json()
    assert turns == []


def test_preview_reports_the_refusal_as_the_answer(w: World) -> None:
    url = f"{API}/workspaces/{w.ws}/rls/preview"
    w.policy()
    w.attrs(w.v1, region=["north"])
    ok = w.client.post(url, headers=w.admin, json={"data_source_id": w.ds, "user_id": w.v1}).json()
    assert ok["allowed"] and ok["visible_rows"] == 20 and ok["clauses"] == [{"column": "region", "values": ["north"]}]
    no = w.client.post(url, headers=w.admin, json={"data_source_id": w.ds, "user_id": w.v3}).json()
    assert not no["allowed"] and no["code"] == "rls_attribute_missing"
    assert ok["enforced"] and no["enforced"]
    # a rule for a role that is never filtered changes nothing, and the preview says so
    w.attrs(w.ed, region=["north"])
    ed = w.client.post(url, headers=w.admin, json={"data_source_id": w.ds, "user_id": w.ed}).json()
    assert ed["protected"] and not ed["enforced"] and ed["allowed"] and ed["clauses"] == []
    assert ed["visible_rows"] > ok["visible_rows"]
    assert w.client.post(url, headers=w.h_ed, json={"data_source_id": w.ds, "user_id": w.v1}).status_code == 403


# ------------------------------------------------------------------ caps


def test_policy_and_embed_caps(w: World, monkeypatch) -> None:
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    monkeypatch.setattr(
        plans, "_workspace_limits", lambda db, ws: ("evaluation", PlanLimits(max_rls_policies=1, max_embed_tokens=1))
    )
    w.policy()
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/rls/policies", headers=w.admin,
        json={"name": "x", "target_id": w.ds, "column": "region", "value_source": {"attr": "r"}, "subjects": [{"type": "role", "id": "viewer"}]},
    )
    assert r.status_code == 402 and r.json()["code"] == "rls_policy_limit"
    assert mint(w).status_code == 201
    r = mint(w)
    assert r.status_code == 402 and r.json()["code"] == "embed_token_limit"
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_EVALUATION_MODE", "true")
    get_settings.cache_clear()
    usage = w.client.get(f"{API}/workspaces/{w.ws}/billing", headers=w.admin).json()["usage"]
    by = {u["key"]: u for u in usage}
    assert by["rls_policies"]["current"] == 1 and by["embed_tokens"]["current"] == 1


# ------------------------------------------------------------------ embed


def mint(w: World, *, origins=("https://app.example.com",), ttl=3600, attrs=None, headers=None, kind="data_source", obj=None):
    return w.client.post(
        f"{API}/workspaces/{w.ws}/embed-tokens",
        headers=headers or w.admin,
        json={"kind": kind, "object_id": obj or w.ds, "origins": list(origins), "attrs": attrs or {}, "ttl_seconds": ttl},
    )


def _embed_run(w: World, token: str, plan=None, **headers):
    plan = plan or {"group_by": [{"column": "region"}], "aggregations": [{"fn": "count", "as": "n"}]}
    return w.client.post(f"{API}/public/embed/{token}/ask/run", json={"plan": plan}, headers=headers)


def test_embed_token_applies_the_rules_of_its_claims(w: World) -> None:
    w.policy(subjects=[{"type": "embed", "id": "*"}])
    tok = mint(w, attrs={"region": ["east"]}).json()
    assert tok["token"].startswith("v1.") and tok["frame_ancestors"] == "frame-ancestors https://app.example.com"
    r = _embed_run(w, tok["token"], Origin="https://app.example.com")
    assert r.status_code == 200, r.text
    assert {row[0]: row[1] for row in r.json()["result"]["rows"]} == {"east": 20}
    assert "frame-ancestors https://app.example.com" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store" and "set-cookie" not in r.headers
    assert r.headers["referrer-policy"] == "no-referrer"
    # the browser cannot change the attributes, nor ride its own cookies / Authorization
    r2 = w.client.post(
        f"{API}/public/embed/{tok['token']}/ask/run?region=north",
        json={"plan": {"select": ["region"], "limit": 100}, "attrs": {"region": ["north"]}},
        headers={**w.admin, "Origin": "https://app.example.com"},
    )
    assert {row[0] for row in r2.json()["result"]["rows"]} == {"east"}
    schema = w.client.get(f"{API}/public/embed/{tok['token']}/ask/schema", headers={"Origin": "https://app.example.com"}).json()
    assert schema["rows"] == 20


def test_embed_without_a_matching_policy_or_attribute_is_closed(w: World) -> None:
    w.policy(subjects=[{"type": "embed", "id": "*"}])
    none = mint(w).json()["token"]
    r = _embed_run(w, none)
    assert r.status_code == 403 and r.json()["code"] == "rls_attribute_missing"
    # a protected source whose policies do not name embed viewers
    w.policy(name="only staff", subjects=[{"type": "role", "id": "viewer"}])
    first = w.client.get(f"{API}/workspaces/{w.ws}/rls/policies", headers=w.admin).json()[0]
    w.client.delete(f"{API}/rls/policies/{first['id']}", headers=w.admin)
    assert _embed_run(w, mint(w, attrs={"region": ["east"]}).json()["token"]).json()["code"] == "rls_no_policy"


def test_embed_origin_is_checked(w: World) -> None:
    tok = mint(w).json()["token"]
    bad = _embed_run(w, tok, Origin="https://evil.example.com")
    assert bad.status_code == 403 and bad.json()["code"] == "embed_origin_not_allowed"
    bad2 = _embed_run(w, tok, Referer="https://evil.example.com/page")
    assert bad2.status_code == 403
    assert _embed_run(w, tok, Referer="https://app.example.com/dash?x=1").status_code == 200
    assert _embed_run(w, tok, Origin="https://app.example.com.evil.com").status_code == 403
    assert _embed_run(w, tok, Origin="http://app.example.com").status_code == 403
    assert _embed_run(w, tok).status_code == 200  # server-to-server: no browser origin


def test_embed_token_expiry_signature_and_revocation(w: World) -> None:
    from pycaret_server.bi_security import embed
    from pycaret_server.db import session as sess_mod

    body = mint(w, ttl=60).json()
    tok = body["token"]
    with sess_mod.session_factory() as db:
        assert embed.verify(db, tok).kind == "data_source"
        with pytest.raises(Exception) as e:
            embed.verify(db, tok, now=time.time() + 61)
        assert e.value.code == "embed_token_expired"
        with pytest.raises(Exception) as e:
            embed.verify(db, tok, origin="https://x.example.com")
        assert e.value.code == "embed_origin_not_allowed"
    head, claims, sig = tok.split(".")
    other = mint(w, origins=("https://other.example.com",)).json()["token"].split(".")[1]
    for forged in (f"{head}.{other}.{sig}", f"{head}.{claims}.{sig[:-2]}AA", "v1.x.y", "v2." + claims + "." + sig, tok + "."):
        r = _embed_run(w, forged)
        assert r.status_code == 401 and r.json()["code"] == "embed_token_invalid", forged
    # a login token is not an embed token
    assert _embed_run(w, w.admin["Authorization"].split()[1]).status_code == 401
    # revoke
    assert w.client.delete(f"{API}/workspaces/{w.ws}/embed-tokens/{body['id']}", headers=w.admin).status_code == 204
    assert _embed_run(w, tok).status_code == 401
    listed = w.client.get(f"{API}/workspaces/{w.ws}/embed-tokens", headers=w.admin).json()
    assert {t["id"]: t["status"] for t in listed}[body["id"]] == "revoked"
    assert all("token" not in t for t in listed)


def test_expired_token_is_refused_over_http(w: World, monkeypatch) -> None:
    tok = mint(w, ttl=60).json()["token"]
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 3600)
    r = _embed_run(w, tok)
    assert r.status_code == 401 and r.json()["code"] == "embed_token_expired"


def test_embed_mint_rules(w: World) -> None:
    assert mint(w, headers=w.h_v1).status_code == 403  # a viewer cannot mint
    assert mint(w, headers=w.h_ed).status_code == 201
    for bad in (
        dict(origins=()), dict(origins=("*",)), dict(origins=("https://*.example.com",)),
        dict(origins=("https://example.com/path",)), dict(origins=("javascript:alert(1)",)),
        dict(origins=("http://example.com",)), dict(ttl=10), dict(ttl=10**9), dict(kind="other"),
    ):
        r = mint(w, **bad)
        assert r.status_code == 422 and r.json()["code"] == "embed_invalid_request", bad
    assert mint(w, obj="nope").status_code == 404
    assert mint(w, origins=("http://localhost:3000",)).status_code == 201
    # another workspace cannot revoke or list these
    from test_security_datasources import _other_tenant

    _ws_b, hb = _other_tenant(w.client)
    tid = mint(w).json()["id"]
    assert w.client.delete(f"{API}/workspaces/{w.ws}/embed-tokens/{tid}", headers=hb).status_code == 403
    assert w.client.get(f"{API}/workspaces/{w.ws}/embed-tokens", headers=hb).status_code == 403
    # an editor cannot revoke someone else's token; an admin can
    assert w.client.delete(f"{API}/workspaces/{w.ws}/embed-tokens/{tid}", headers=w.h_ed).status_code == 403
    assert w.client.delete(f"{API}/workspaces/{w.ws}/embed-tokens/{tid}", headers=w.admin).status_code == 204


def test_embed_dies_with_its_creator_and_target(w: World) -> None:
    from pycaret_server.db import WorkspaceMember
    from pycaret_server.db import session as sess_mod

    tok = mint(w, headers=w.h_ed).json()["token"]
    assert _embed_run(w, tok).status_code == 200
    with sess_mod.session_factory() as db:
        for m in db.query(WorkspaceMember).filter_by(user_id=w.ed):
            db.delete(m)
        db.commit()
    assert _embed_run(w, tok).status_code == 401


def test_embed_check_route_and_headers(w: World) -> None:
    tok = mint(w, kind="dashboard", obj="dash-1", origins=("https://a.example.com", "https://b.example.com")).json()["token"]
    r = w.client.get(f"{API}/public/embed/{tok}/check", headers={"Origin": "https://b.example.com"})
    assert r.status_code == 200
    j = r.json()
    assert j["kind"] == "dashboard" and j["object_id"] == "dash-1"
    assert j["frame_ancestors"] == "frame-ancestors https://a.example.com https://b.example.com"
    assert "attrs" not in j
    # a dashboard token does not open the data-source routes
    assert _embed_run(w, tok).status_code == 401


def test_demo_accounts_cannot_define_rules_or_tokens() -> None:
    from pycaret_server import demo

    for m, p in (
        ("POST", "/workspaces/{workspace_id}/rls/policies"),
        ("PATCH", "/rls/policies/{policy_id}"),
        ("DELETE", "/rls/policies/{policy_id}"),
        ("PUT", "/workspaces/{workspace_id}/rls/attributes/{user_id}"),
        ("POST", "/workspaces/{workspace_id}/embed-tokens"),
        ("DELETE", "/workspaces/{workspace_id}/embed-tokens/{token_id}"),
    ):
        assert demo.route_restriction(m, p), (m, p)


def test_caps_are_in_the_evaluation_limits() -> None:
    from pycaret_server.api.billing import PlanLimitsRead
    from pycaret_server.config import DEFAULT_PLAN_LIMITS

    assert DEFAULT_PLAN_LIMITS["evaluation"]["max_rls_policies"] == 10
    assert DEFAULT_PLAN_LIMITS["evaluation"]["max_embed_tokens"] == 25
    assert {"max_rls_policies", "max_embed_tokens"} <= set(PlanLimitsRead.model_fields)
