"""Write-back of a deployment's scored list to HubSpot / Shopify / WooCommerce (CRMSYNC).

Every external API is mocked with ``respx``. The rules are the ones of batch files and scheduled lists:
opt-out list first, the deployment's decision rule, the stable control group, then a logged run.
"""

from __future__ import annotations

import json

import httpx
import numpy as np
import pandas as pd
import pytest
import respx
from _project_world import World, client, make_world  # noqa: F401
from test_batch_predictions import FEATURES, _make_deployment

HS = "https://api.hubapi.com/crm/v3/objects/contacts/batch/update"
SHOP = "https://my-store.myshopify.com/admin/api/2026-10"
WOO = "https://shop.example.com/wp-json/wc/v3"
N = 40


@pytest.fixture(autouse=True)
def env(monkeypatch):
    from pycaret_server.config import get_settings
    from pycaret_server.datasources import store_common
    from pycaret_server.serving import reset_registry

    monkeypatch.setattr(store_common, "_sleep", lambda _s: None)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_CONNECTOR_PUSH_USER", "1000")
    get_settings.cache_clear()
    reset_registry()
    yield
    get_settings.cache_clear()
    reset_registry()


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _db():
    from pycaret_server.db import get_session

    return get_session()


def _frame(n: int = N, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    df = pd.DataFrame(rng.normal(size=(n, 3)), columns=FEATURES)
    df.insert(0, "customer_id", [1000 + i for i in range(n)])
    df.insert(1, "email", [f"p{i}@x.com" for i in range(n)])
    return df


def _rule(w: World, dep: str, threshold: float = 0.5) -> None:
    from pycaret_server.db import Deployment

    s = _db()
    try:
        d = s.get(Deployment, dep)
        d.trial_id = w.trial
        d.decision_rule = {"trial_id": w.trial, "positive_class": "1", "threshold": threshold}
        s.commit()
    finally:
        s.close()


def _source(w: World, df: pd.DataFrame | None = None) -> str:
    df = _frame() if df is None else df
    r = w.client.post(
        f"/api/v1/workspaces/{w.ws}/data-sources/upload",
        headers=w.h("admin"),
        files={"file": ("people.csv", df.to_csv(index=False).encode(), "text/csv")},
        data={"name": "people"},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _connection(w: World, kind: str, config: dict, secret: str = "tok") -> str:
    h = w.h("admin")
    sid = w.client.post(
        f"/api/v1/workspaces/{w.ws}/secrets",
        headers=h,
        json={"name": f"k-{kind}", "kind": "opaque", "value": secret},
    ).json()["id"]
    r = w.client.post(
        f"/api/v1/workspaces/{w.ws}/connections",
        headers=h,
        json={"name": kind, "kind": kind, "config": config, "secret_id": sid},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _opt_out(w: World, *values: str) -> None:
    r = w.client.post(
        f"/api/v1/workspaces/{w.ws}/opt-outs", json={"values": list(values)}, headers=w.h("editor")
    )
    assert r.status_code == 200, r.text


def _push(w: World, dep: str, body: dict):
    return w.client.post(f"/api/v1/deployments/{dep}/crm-push", headers=w.h("admin"), json=body)


def _wait(w: World, dep: str, run_id: str, timeout: float = 60) -> dict:
    """The run row once the background job has finished it."""
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        runs = w.client.get(f"/api/v1/deployments/{dep}/crm-pushes", headers=w.h("admin")).json()["runs"]
        run = next(r for r in runs if r["id"] == run_id)
        if run["status"] in ("succeeded", "partial", "failed", "cancelled"):
            return run
        time.sleep(0.1)
    raise AssertionError("the push did not finish")


def _real(w: World, dep: str, body: dict, n: int | None = None) -> dict:
    """Preview, confirm, queue and wait: the finished run."""
    if n is None:
        n = _push(w, dep, body).json()["counts"]["to_write"]
    r = _push(w, dep, {**body, "dry_run": False, "confirm_write": n})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "queued"
    return _wait(w, dep, r.json()["run_id"])


def _hubspot_body(w: World, dep: str, **extra) -> dict:
    return {
        "connection_id": _connection(w, "hubspot", {}),
        "data_source_id": _source(w),
        "target": "contacts",
        "id_column": "customer_id",
        **extra,
    }


def _hubspot_mock(fail_ids: tuple[str, ...] = ()):
    """Route recording what is written: ``{field: {id: value}}``."""
    written: dict[str, dict[str, str]] = {}
    cleared: dict[str, set[str]] = {}

    def reply(request: httpx.Request) -> httpx.Response:
        inputs = json.loads(request.content)["inputs"]
        errors = []
        for item in inputs:
            if item["id"] in fail_ids:
                errors.append({"message": "no such contact", "context": {"ids": [item["id"]]}})
                continue
            for k, v in item["properties"].items():
                if v == "":
                    cleared.setdefault(k, set()).add(item["id"])
                else:
                    written.setdefault(k, {})[item["id"]] = v
        return httpx.Response(207 if errors else 200, json={"results": [{}], "errors": errors})

    reply.cleared = cleared  # type: ignore[attr-defined]
    return reply, written


def _expected(w: World, dep: str) -> pd.DataFrame:
    """What the model says about the test frame (same as the scheduled list would)."""
    from pycaret_server.db import Deployment
    from pycaret_server.serving import get_registry

    s = _db()
    try:
        d = s.get(Deployment, dep)
        from pycaret_server.batch_predictions import _artifact_uri

        uri = _artifact_uri(s, d)
        preds, _ = get_registry().predict_frame(d.endpoint_slug, uri, _frame()[FEATURES])
    finally:
        s.close()
    out = _frame()
    out["p"] = preds["probability_1"].to_numpy()
    return out


# --------------------------------------------------------------------------- preview


@respx.mock
def test_preview_counts_and_writes_nothing(world: World) -> None:
    from pycaret_server.db import CrmPushRun, ScoredRow, SuppressionExclusion

    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep)
    _opt_out(w, "p3@x.com")
    route = respx.post(HS)
    r = _push(w, dep, _hubspot_body(w, dep, control_pct=25))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["dry_run"] is True and body["run_id"] is None and not route.called
    c = body["counts"]
    assert c["rows_read"] == N and c["opted_out"] == 1 and c["control"] > 0
    assert c["to_write"] == N - 1 and c["skipped"] == 0
    assert len(body["sample"]) == 10 and body["has_rule"] is True
    # ``reasons`` came with the reason codes: None unless the request names a field for it.
    assert body["fields"] == {
        "score": "mymlflow_score",
        "decision": "mymlflow_decision",
        "reasons": None,
    }
    s = _db()
    try:
        assert s.query(CrmPushRun).count() == 0 and s.query(ScoredRow).count() == 0
        assert s.query(SuppressionExclusion).count() == 0  # a preview leaves no audit row
    finally:
        s.close()


# ------------------------------------------------------------------- the whole rule set


@respx.mock
def test_hubspot_push_obeys_opt_out_rule_control_and_is_monitored(world: World) -> None:
    from pycaret_server import action_monitor
    from pycaret_server.db import CrmPushRun, PredictionLog, ScoredRow, SuppressionExclusion

    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep, 0.5)
    _opt_out(w, "p3@x.com", "1007")  # by email and by customer id
    body = _hubspot_body(w, dep, control_pct=30)
    reply, written = _hubspot_mock()
    route = respx.post(HS).mock(side_effect=reply)

    # No confirmation, or a wrong one: nothing is written.
    assert _push(w, dep, {**body, "dry_run": False}).json()["code"] == "crm_push_confirm_required"
    preview = _push(w, dep, body).json()
    to_write = preview["counts"]["to_write"]
    assert preview["counts"]["opted_out"] == 2 and to_write == N - 2
    wrong = _push(w, dep, {**body, "dry_run": False, "confirm_write": to_write + 1})
    assert wrong.status_code == 409 and wrong.json()["code"] == "crm_push_counts_changed"
    assert not route.called

    out = _real(w, dep, body, to_write)
    assert out["status"] == "succeeded" and out["counts"]["written"] == to_write
    assert out["counts"]["opted_out"] == 2 and out["counts"]["failed"] == 0

    exp = _expected(w, dep).set_index("customer_id")
    decisions, scores = written["mymlflow_decision"], written["mymlflow_score"]
    # 1. opted-out people are never written
    assert "1003" not in decisions and "1007" not in decisions
    assert "1003" not in scores and "1007" not in scores and len(decisions) == to_write
    # 3. the control group is the product's one stable draw, written as a marker and with no score
    scope = action_monitor.in_control
    held = {
        str(i)
        for i, row in exp.iterrows()
        if row["p"] >= 0.5 and scope(dep, i, 30) and i not in (1003, 1007)
    }
    assert held and {i for i, v in decisions.items() if v == "control"} == held
    assert not held & set(scores) and set(scores) == set(decisions) - held
    # 2. the rule's yes/no at the cut-off and the score are both written
    for cid, v in decisions.items():
        if v != "control":
            assert v == ("yes" if exp.loc[int(cid), "p"] >= 0.5 else "no")
            assert float(scores[cid]) == pytest.approx(exp.loc[int(cid), "p"], abs=1e-4)
    # 4. a run with counts, run log and scored ids (outcomes by id work)
    s = _db()
    try:
        run = s.get(CrmPushRun, out["id"])
        assert run.kind == "hubspot" and run.counts["control"] == len(held)
        assert run.monitoring["logged"] is True and run.monitoring["scored_ids"] == to_write
        rows = s.query(ScoredRow).filter(ScoredRow.source_id == run.id).all()
        assert {r.source for r in rows} == {"crm"} and len(rows) == to_write
        assert {r.business_id for r in rows if r.control} == held
        assert s.query(PredictionLog).filter(PredictionLog.request_id == run.id).one().source == "crm"
        assert s.query(SuppressionExclusion).filter_by(source="crm").one().rows_excluded == 2
    finally:
        s.close()
    hist = w.client.get(f"/api/v1/deployments/{dep}/crm-pushes", headers=w.h("admin")).json()["runs"]
    assert hist[0]["id"] == run.id and hist[0]["counts"]["written"] == to_write

    # Real outcomes by id measure the push like any list.
    sent = w.client.post(
        f"/api/v1/deployments/{dep}/outcomes",
        headers=w.h("admin"),
        json={"outcomes": [{"id": "1001", "value": "yes"}]},
    )
    assert sent.json()["matched"] == 1


@respx.mock
def test_failed_people_are_counted_and_not_recorded_as_acted_on(world: World) -> None:
    from pycaret_server.db import ScoredRow

    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep)
    body = _hubspot_body(w, dep)
    reply, written = _hubspot_mock(fail_ids=("1002",))
    respx.post(HS).mock(side_effect=reply)
    n = _push(w, dep, body).json()["counts"]["to_write"]
    r = _real(w, dep, body, n)
    assert r["status"] == "partial" and r["counts"]["failed"] == 1 and r["counts"]["written"] == n - 1
    assert r["errors"][0]["id"] == "1002"
    s = _db()
    try:
        ids = {x.business_id for x in s.query(ScoredRow).filter_by(source_id=r["id"])}
        assert "1002" not in ids and len(ids) == n - 1
    finally:
        s.close()


@respx.mock
def test_without_a_rule_only_the_score_goes_and_control_still_gets_its_marker(world: World) -> None:
    w = world
    dep = _make_deployment(w.ws)
    reply, written = _hubspot_mock()
    respx.post(HS).mock(side_effect=reply)
    body = _hubspot_body(w, dep)
    plain = _push(w, dep, body).json()
    assert plain["has_rule"] is False and "no_action_rule" in plain["warnings"]
    _real(w, dep, body, N)
    assert "mymlflow_decision" not in written and len(written["mymlflow_score"]) == N

    written.clear()
    with_control = {**body, "control_pct": 25}
    _real(w, dep, with_control)
    held = {i for i, v in written["mymlflow_decision"].items() if v == "control"}
    assert held and set(written["mymlflow_decision"].values()) == {"control"}
    assert not held & set(written["mymlflow_score"])


@respx.mock
def test_warns_when_a_control_group_used_before_is_switched_off(world: World) -> None:
    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep)
    reply, _written = _hubspot_mock()
    respx.post(HS).mock(side_effect=reply)
    body = _hubspot_body(w, dep)
    first = {**body, "control_pct": 30}
    _real(w, dep, first)
    again = _push(w, dep, body).json()
    assert "control_group_used_before" in again["warnings"]


@respx.mock
def test_email_ids_are_checked_against_the_opt_out_list(world: World) -> None:
    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep)
    _opt_out(w, "p5@x.com")
    reply, written = _hubspot_mock()
    route = respx.post(HS).mock(side_effect=reply)
    body = _hubspot_body(w, dep, id_column="email", id_property="email")
    n = _push(w, dep, body).json()["counts"]["to_write"]
    assert n == N - 1
    _real(w, dep, body, n)
    assert "p5@x.com" not in written["mymlflow_decision"] and len(written["mymlflow_decision"]) == n
    sent = json.loads(route.calls[0].request.content)["inputs"][0]
    assert sent["idProperty"] == "email"


# ------------------------------------------------------------------- Shopify and WooCommerce


@respx.mock
def test_shopify_gets_tags_with_the_control_marker(world: World) -> None:
    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep)
    _opt_out(w, "1001")
    tags: dict[str, str] = {}

    def get(request: httpx.Request) -> httpx.Response:
        cid = request.url.path.rsplit("/", 1)[-1].removesuffix(".json")
        return httpx.Response(200, json={"customer": {"tags": tags.get(cid, "vip")}})

    respx.get(url__regex=rf"{SHOP}/customers/\d+\.json.*").mock(side_effect=get)

    def put(request: httpx.Request) -> httpx.Response:
        cid = request.url.path.rsplit("/", 1)[-1].removesuffix(".json")
        tags[cid] = json.loads(request.content)["customer"]["tags"]
        return httpx.Response(200, json={})

    respx.put(url__regex=rf"{SHOP}/customers/\d+\.json.*").mock(side_effect=put)
    body = {
        "connection_id": _connection(w, "shopify", {"shop": "my-store"}),
        "data_source_id": _source(w),
        "target": "customers",
        "id_column": "customer_id",
        "control_pct": 50,
    }
    n = _push(w, dep, body).json()["counts"]["to_write"]
    assert n == N - 1
    r = _real(w, dep, body, n)
    assert r["counts"]["written"] == N - 1 and "1001" not in tags
    assert all("vip" in t for t in tags.values())  # other tags are kept
    marked = [t for t in tags.values() if "mymlflow_decision:control" in t]
    assert marked and all("mymlflow_score:" not in t for t in marked)
    assert all("mymlflow_decision:" in t for t in tags.values())


@respx.mock
def test_woocommerce_gets_meta_fields(world: World) -> None:
    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep)
    sent: dict[str, dict[str, str]] = {}

    def put(request: httpx.Request) -> httpx.Response:
        cid = request.url.path.rsplit("/", 1)[-1]
        for m in json.loads(request.content)["meta_data"]:
            sent.setdefault(m["key"], {})[cid] = m["value"]
        return httpx.Response(200, json={})

    respx.put(url__regex=rf"{WOO}/customers/\d+.*").mock(side_effect=put)
    body = {
        "connection_id": _connection(w, "woocommerce", {"site_url": "https://shop.example.com/"}, "a:b"),
        "data_source_id": _source(w),
        "target": "customers",
        "id_column": "customer_id",
        "control_pct": 50,
    }
    _real(w, dep, body)
    assert set(sent["mymlflow_decision"].values()) <= {"yes", "no", "control"}
    assert "control" in sent["mymlflow_decision"].values()
    assert not {k for k, v in sent["mymlflow_decision"].items() if v == "control"} & set(sent["mymlflow_score"])


# --------------------------------------------------------------------------- refusals


@respx.mock
def test_refusals_and_roles(world: World) -> None:
    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep)
    route = respx.post(HS)
    body = _hubspot_body(w, dep)
    codes = {
        "connector_push_unsupported": {**body, "target": "deals"},
        "connector_push_field_not_allowed": {**body, "score_field": "email"},
        "connector_push_invalid_field": {**body, "decision_field": "bad name!"},
        "crm_push_id_column_missing": {**body, "id_column": "nope"},
    }
    for code, payload in codes.items():
        r = _push(w, dep, payload)
        assert r.json()["code"] == code, (code, r.text)
    assert not route.called
    viewer = w.client.post(
        f"/api/v1/deployments/{dep}/crm-push", headers=w.h("wsviewer"), json=body
    )
    assert viewer.status_code == 403


@respx.mock
def test_too_many_people_for_one_push(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_CRM_PUSH_MAX_PEOPLE", "5")
    get_settings.cache_clear()
    w = world
    dep = _make_deployment(w.ws)
    body = _hubspot_body(w, dep)
    r = _push(w, dep, {**body, "dry_run": False, "confirm_write": N})
    assert r.status_code == 422 and r.json()["code"] == "crm_push_too_many_rows"


@respx.mock
def test_a_rejected_key_fails_the_run_and_says_so(world: World) -> None:
    from pycaret_server.db import CrmPushRun, ScoredRow

    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep)
    respx.post(HS).mock(return_value=httpx.Response(403))
    body = _hubspot_body(w, dep)
    run_row = _real(w, dep, body, N)
    assert run_row["status"] == "failed" and run_row["error_code"] == "crm_push_failed"
    s = _db()
    try:
        run = s.query(CrmPushRun).one()
        assert run.status == "failed" and run.counts["written"] == 0 and run.counts["unsure"] == N
        assert s.query(ScoredRow).count() == 0  # nothing is claimed as acted on
    finally:
        s.close()


# ----------------------------------------------------------------- the older pair-by-pair push


@respx.mock
def test_raw_push_leaves_out_opted_out_people(world: World) -> None:
    w = world
    _opt_out(w, "b@x.com")
    cid = _connection(w, "hubspot", {})
    reply, written = _hubspot_mock()
    respx.post(HS).mock(side_effect=reply)
    url = f"/api/v1/workspaces/{w.ws}/connections/{cid}/push"
    body = {
        "target": "contacts",
        "field": "mymlflow_ltv",
        "id_property": "email",
        "records": [{"id": "a@x.com", "value": "1"}, {"id": "B@x.com", "value": "2"}],
    }
    dry = w.client.post(url, headers=w.h("admin"), json=body).json()
    assert dry["total"] == 1 and dry["opted_out"] == 1
    real = w.client.post(url, headers=w.h("admin"), json={**body, "dry_run": False}).json()
    assert real["updated"] == 1 and real["opted_out"] == 1
    assert set(written["mymlflow_ltv"]) == {"a@x.com"}


# ------------------------------------------------------------ opt-out after write, batches, retries


@respx.mock
def test_people_who_opt_out_after_being_written_are_cleared(world: World) -> None:
    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep)
    reply, written = _hubspot_mock()
    respx.post(HS).mock(side_effect=reply)
    body = _hubspot_body(w, dep)
    first = _real(w, dep, body)
    assert first["counts"]["written"] == N and first["counts"]["cleared"] == 0

    written.clear()
    _opt_out(w, "p4@x.com", "1009")  # one by email, one by customer id
    second = _real(w, dep, body)
    assert second["status"] == "succeeded"
    assert second["counts"]["opted_out"] == 2 and second["counts"]["written"] == N - 2
    assert second["counts"]["cleared"] == 2
    for prop in ("mymlflow_decision", "mymlflow_score"):
        assert reply.cleared[prop] == {"1004", "1009"}  # type: ignore[attr-defined]
        assert not {"1004", "1009"} & set(written[prop])
    again = _real(w, dep, body)  # safe to repeat
    assert again["counts"]["cleared"] == 2


@respx.mock
def test_a_list_where_everybody_opted_out_only_clears(world: World) -> None:
    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep)
    reply, written = _hubspot_mock()
    respx.post(HS).mock(side_effect=reply)
    body = _hubspot_body(w, dep)
    _real(w, dep, body)
    written.clear()
    _opt_out(w, *[f"p{i}@x.com" for i in range(N)])
    run = _real(w, dep, body, 0)
    assert run["status"] == "succeeded" and not written
    assert run["counts"]["written"] == 0 and run["counts"]["cleared"] == N


@respx.mock
def test_big_lists_go_in_batches_and_survive_a_rate_limit(world: World, monkeypatch) -> None:
    from pycaret_server import crm_push

    monkeypatch.setattr(crm_push, "CHUNK", 10)
    waits: list[float] = []
    from pycaret_server.datasources import store_common

    monkeypatch.setattr(store_common, "_sleep", waits.append)
    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep)
    reply, written = _hubspot_mock()
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] <= 4:  # the client's own 3 retries are used up: the batch is retried
            return httpx.Response(429, headers={"retry-after": "1"})
        return reply(request)

    route = respx.post(HS).mock(side_effect=flaky)
    run = _real(w, dep, _hubspot_body(w, dep), N)
    assert run["status"] == "succeeded" and run["counts"]["written"] == N
    assert run["counts"]["progress"] == {"done": N, "total": N}
    assert route.call_count >= 4 + 2 * (N // 10)  # decision + score per batch of 10
    assert crm_push.RETRY_WAITS[0] in waits
    assert len(written["mymlflow_score"]) == N


# --------------------------------------------------------------------- drivers: clearing


@respx.mock
def test_drivers_clear_a_field() -> None:
    from pycaret_server.datasources import get_driver

    hs = respx.post(HS).mock(return_value=httpx.Response(200, json={"results": [{}]}))
    res = get_driver("hubspot").push(
        config={}, secret_value="t", table="contacts", field_name="mymlflow_score",
        records=[{"id": "9", "value": ""}], clear=True,
    )
    assert res.updated == 1
    assert json.loads(hs.calls[0].request.content)["inputs"][0]["properties"] == {"mymlflow_score": ""}

    respx.get(url__regex=rf"{SHOP}/customers/7\.json.*").mock(
        return_value=httpx.Response(
            200, json={"customer": {"tags": "vip, mymlflow_score:0.5, mymlflow_decision:yes"}}
        )
    )
    put = respx.put(f"{SHOP}/customers/7.json").mock(return_value=httpx.Response(200, json={}))
    res = get_driver("shopify").push(
        config={"shop": "my-store"}, secret_value="tok", table="customers",
        field_name="mymlflow_score", records=[{"id": "7", "value": ""}], clear=True,
    )
    assert res.updated == 1
    assert json.loads(put.calls[0].request.content)["customer"]["tags"] == "vip, mymlflow_decision:yes"

    woo = respx.put(f"{WOO}/customers/5").mock(return_value=httpx.Response(200, json={}))
    res = get_driver("woocommerce").push(
        config={"site_url": "https://shop.example.com/"}, secret_value="a:b", table="customers",
        field_name="mymlflow_score", records=[{"id": "5", "value": ""}], clear=True,
    )
    assert res.updated == 1
    assert json.loads(woo.calls[0].request.content) == {
        "meta_data": [{"key": "mymlflow_score", "value": ""}]
    }


# ------------------------------------------------------------ cancelling and stuck pushes


def _fake_run(w: World, dep: str, status: str, counts: dict | None = None) -> str:
    from pycaret_server.db import CrmPushRun

    s = _db()
    try:
        run = CrmPushRun(
            workspace_id=w.ws,
            deployment_id=dep,
            kind="hubspot",
            target="contacts",
            id_column="customer_id",
            fields={"score": "mymlflow_score", "decision": "mymlflow_decision", "confirmed": 1},
            status=status,
            counts=counts,
        )
        s.add(run)
        s.commit()
        return run.id
    finally:
        s.close()


def test_a_waiting_push_is_cancelled_at_once_and_a_finished_one_cannot_be(world: World) -> None:
    w = world
    dep = _make_deployment(w.ws)
    rid = _fake_run(w, dep, "queued")
    url = f"/api/v1/deployments/{dep}/crm-pushes/{rid}/cancel"
    assert w.client.post(url, headers=w.h("wsviewer")).status_code == 403
    r = w.client.post(url, headers=w.h("admin"))
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    again = w.client.post(url, headers=w.h("admin"))
    assert again.status_code == 409 and again.json()["code"] == "crm_push_not_cancellable"
    gone = w.client.post(f"/api/v1/deployments/{dep}/crm-pushes/nope/cancel", headers=w.h("admin"))
    assert gone.status_code == 404 and gone.json()["code"] == "crm_push_not_found"


@respx.mock
def test_a_running_push_stops_after_the_current_batch(world: World, monkeypatch) -> None:
    from pycaret_server import crm_push
    from pycaret_server.db import CrmPushRun, ScoredRow

    monkeypatch.setattr(crm_push, "CHUNK", 10)
    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep)
    reply, written = _hubspot_mock()
    calls = {"n": 0}

    def cancel_during_batch_two(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 3:  # second batch, decision field: the user clicks Cancel
            s = _db()
            try:
                run = s.query(CrmPushRun).one()
                assert crm_push.request_cancel(s, run) == "cancelling"
            finally:
                s.close()
        return reply(request)

    respx.post(HS).mock(side_effect=cancel_during_batch_two)
    run = _real(w, dep, _hubspot_body(w, dep), N)
    assert run["status"] == "cancelled"
    assert run["counts"]["written"] == 20 and run["counts"]["progress"] == {"done": 20, "total": N}
    assert len(written["mymlflow_score"]) == 20  # the batch in hand was finished, nothing after it
    s = _db()
    try:
        assert s.query(ScoredRow).filter_by(source_id=run["id"]).count() == 20
    finally:
        s.close()


def test_a_push_with_no_progress_for_30_minutes_is_failed(world: World) -> None:
    from datetime import UTC, datetime, timedelta

    from pycaret_server import crm_push
    from pycaret_server.db import CrmPushRun

    w = world
    dep = _make_deployment(w.ws)
    old = (datetime.now(UTC) - timedelta(minutes=45)).isoformat()
    fresh = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    stuck = _fake_run(w, dep, "running", {"heartbeat": old})
    cancelling = _fake_run(w, dep, "cancelling", {"heartbeat": old})
    alive = _fake_run(w, dep, "running", {"heartbeat": fresh})
    done = _fake_run(w, dep, "succeeded", {"heartbeat": old})
    assert crm_push.reap_stuck() == 2
    s = _db()
    try:
        by = {r.id: r for r in s.query(CrmPushRun).all()}
        assert by[stuck].status == "failed" and by[stuck].error_code == "crm_push_stuck"
        assert by[cancelling].status == "failed"
        assert by[alive].status == "running" and by[done].status == "succeeded"
    finally:
        s.close()


def test_migration_follows_the_actmon_head() -> None:
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    import pycaret_server

    root = Path(pycaret_server.__file__).parent
    cfg = Config()
    cfg.set_main_option("script_location", str(root / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_revision("f7d3b9a5c1e8").down_revision == "f1a3c5e7b9d2"
    # Later revisions are chained on top at integration (INT21a): one head,
    # and this revision is on its line.
    heads = script.get_heads()
    assert len(heads) == 1
    assert "f7d3b9a5c1e8" in {r.revision for r in script.walk_revisions("base", heads[0])}


# ------------------------------------------------------------ INT21b: reason codes


def test_reason_codes_travel_in_an_optional_field(monkeypatch):
    import pandas as pd

    from pycaret_server import crm_push
    from pycaret_server.reasoncodes import service as rc

    monkeypatch.setattr(rc, "active", lambda db, d: {"top_n": 2})
    scored = pd.DataFrame(
        {
            "reason_1_code": ["R03", ""],
            "reason_1_text": ["Debt is high relative to income", ""],
            "reason_2_code": ["R07", ""],
            "reason_2_text": ["", ""],
            "reason_codes": ["R03|R07", ""],
        }
    )
    pairs = crm_push.reason_columns(None, None, scored)
    assert pairs == [("reason_1_code", "reason_1_text"), ("reason_2_code", "reason_2_text")]
    assert crm_push.reasons_text(scored.loc[0], pairs) == "R03: Debt is high relative to income | R07"
    assert crm_push.reasons_text(scored.loc[1], pairs) == ""
    monkeypatch.setattr(rc, "active", lambda db, d: None)
    assert crm_push.reason_columns(None, None, scored) is None

    spec = crm_push.PushSpec("id", "contacts", None, "mymlflow_score", "mymlflow_decision", reasons_field="mymlflow_reasons")
    assert crm_push._fields(spec)[-1] == ("mymlflow_reasons", "reasons")
    plain = crm_push.PushSpec("id", "contacts", None, "mymlflow_score", "mymlflow_decision")
    assert [k for _f, k in crm_push._fields(plain)] == ["decision", "score"]
