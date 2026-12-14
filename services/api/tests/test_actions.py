"""Actions after prediction: destinations, rules, triggers, safety, delivery log."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging

import httpx
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_pred_schedules import (  # noqa: F401  (fixtures: autouse env + deployment/source setup)
    SENT,
    _create,
    _frame,
    _run,
    env,
    setup,
    world,
)

from pycaret_server.actions import conditions, dispatch, senders, templating
from pycaret_server.actions.errors import ActionError

TOKEN = "123456789:" + "A" * 35
SLACK = "https://hooks.slack.com/services/T000/B000/XXXXXXXX"
ZAP = "https://hooks.zapier.com/hooks/catch/1/abc/"


class Net:
    """Replaces the network: records requests, answers from a queue (default 200)."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.answers: list[object] = []

    def __call__(self, url, *, body, headers):
        self.calls.append({"url": url, "body": body, "headers": headers})
        a = self.answers.pop(0) if self.answers else 200
        if isinstance(a, BaseException):
            raise a
        return httpx.Response(a, request=httpx.Request("POST", url))

    def json(self, i: int = -1) -> dict:
        return json.loads(self.calls[i]["body"])


@pytest.fixture
def net(monkeypatch):
    n = Net()
    monkeypatch.setattr(senders, "_post", n)
    monkeypatch.setattr(senders, "BACKOFF_SECONDS", (0.0, 0.0))
    return n


def _dest(w, who="admin", **over):
    body = {"name": "Slack sales", "kind": "slack", "url": SLACK}
    body.update(over)
    return w.client.post(f"/api/v1/workspaces/{w.ws}/action-destinations", headers=w.h(who), json=body)


def _rule(w, dep, dest, who="admin", **over):
    body = {
        "name": "Churn alert",
        "trigger": "prediction.completed",
        "condition": {"column": "probability_1", "op": ">=", "value": 0, "min_rows": 1},
        "destination_id": dest,
    }
    body.update(over)
    return w.client.post(f"/api/v1/deployments/{dep}/action-rules", headers=w.h(who), json=body)


def _deliveries(w, dep, who="admin", **q):
    r = w.client.get(f"/api/v1/deployments/{dep}/action-deliveries", headers=w.h(who), params=q)
    assert r.status_code == 200, r.text
    return r.json()["items"]


# ------------------------------------------------------------------ pure parts


def test_template_validates_and_escapes():
    assert templating.validate("  {{rule}} has {{count}}  ") == "{{rule}} has {{count}}"
    assert templating.validate("   ") is None
    with pytest.raises(Exception, match="unknown field"):
        templating.validate("{{password}}")
    with pytest.raises(Exception, match="at most"):
        templating.validate("x" * 501)
    out = templating.render("Hi {{rule}}", {"rule": "<!channel> & <@U1>\x07"}, kind="slack")
    assert out == "Hi &lt;!channel&gt; &amp; &lt;@U1&gt;"
    # other channels get the value as plain text, cut and without control characters
    long = templating.render("{{rule}}", {"rule": "a\nb\x00" + "z" * 400}, kind="telegram")
    assert "\x00" not in long and len(long) <= 200 and long.startswith("a b")


def test_condition_validation():
    assert conditions.normalise("prediction.completed", None) == {"min_rows": 1}
    c = conditions.normalise(
        "prediction.completed", {"column": " p ", "op": ">=", "value": "0.7", "min_rows": 3}
    )
    assert c == {"min_rows": 3, "column": "p", "op": ">=", "value": 0.7}
    for bad in (
        {"op": "~~", "column": "p", "value": 1},
        {"column": "p", "op": ">=", "value": "abc"},
        {"min_rows": 0},
        {"min_rows": True},
        {"column": "p", "op": ">="},
    ):
        with pytest.raises(Exception):  # noqa: B017
            conditions.normalise("prediction.completed", bad)
    assert conditions.normalise("drift.alert", {"min_psi": "0.3"}) == {"min_psi": 0.3}
    assert conditions.normalise("retrain.finished", {"outcomes": ["kept", "kept"]}) == {
        "outcomes": ["kept"]
    }
    with pytest.raises(Exception):  # noqa: B017
        conditions.normalise("retrain.finished", {"outcomes": ["pending"]})
    with pytest.raises(Exception, match="unknown trigger"):
        conditions.normalise("run.failed", {})


def test_prediction_condition_counts_rows_of_the_result():
    t = pd.DataFrame(
        {"id": list("abcd"), "p": [0.1, 0.8, 0.9, 0.75], "label": ["x", "y", "y", "x"]}
    )
    v = conditions.evaluate_prediction({"column": "p", "op": ">", "value": 0.7, "min_rows": 3}, t, 4)
    assert v.fire and v.count == 3
    assert not conditions.evaluate_prediction(
        {"column": "p", "op": ">", "value": 0.7, "min_rows": 4}, t, 4
    ).fire
    assert conditions.evaluate_prediction({"min_rows": 5}, t, 4).fire is False
    assert conditions.evaluate_prediction({"min_rows": 2}, t, 4).count == 4
    miss = conditions.evaluate_prediction({"column": "nope", "op": ">", "value": 1}, t, 4)
    assert not miss.fire and miss.error.code == "action_column_missing"
    txt = conditions.evaluate_prediction({"column": "label", "op": ">", "value": 1}, t, 4)
    assert not txt.fire and txt.error.code == "action_condition_needs_number"


def test_payload_cap_drops_the_sample_first(monkeypatch):
    monkeypatch.setenv("PYCARET_ACTIONS_MAX_PAYLOAD_BYTES", "1024")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    data = {"title": "t", "sample": [{"a": "x" * 300}] * 10, "matched_rows": 10}
    slim = senders.cap_data(data)
    assert slim["sample"] == [] and slim["sample_dropped"] is True and slim["matched_rows"] == 10
    get_settings.cache_clear()


# ------------------------------------------------------------------ destinations API


def test_destination_secrets_are_encrypted_and_never_returned(world):
    w = world
    r = _dest(w)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "slack" and body["hint"] == "hooks.slack.com"
    assert "url" not in body and SLACK not in r.text
    from pycaret_server.db import ActionDestination
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        row = db.get(ActionDestination, body["id"])
        assert row.url_encrypted and "hooks.slack.com" not in row.url_encrypted
        assert row.config["url_host"] == "hooks.slack.com"
    got = w.client.get(f"/api/v1/action-destinations/{body['id']}", headers=w.h("wsviewer"))
    assert got.status_code == 200 and SLACK not in got.text
    listing = w.client.get(f"/api/v1/workspaces/{w.ws}/action-destinations", headers=w.h("viewer"))
    assert [x["id"] for x in listing.json()["items"]] == [body["id"]]


def test_telegram_destination_keeps_the_token_out_of_every_answer(world):
    w = world
    r = _dest(w, name="Bot", kind="telegram", url=None, bot_token=TOKEN, chat_id="-1001234567")
    assert r.status_code == 201, r.text
    assert TOKEN not in r.text and r.json()["hint"] == "…" + "4567"
    for bad in (
        {"bot_token": "not-a-token"},
        {"chat_id": "my chat"},
        {"chat_id": None},
    ):
        body = {"name": "x", "kind": "telegram", "bot_token": TOKEN, "chat_id": "42", **bad}
        assert (
            w.client.post(
                f"/api/v1/workspaces/{w.ws}/action-destinations", headers=w.h("admin"), json=body
            ).status_code
            == 422
        )


def test_destination_hosts_and_ssrf(world):
    w = world
    cases = [
        (
            {"kind": "slack", "url": "https://evil.example.com/services/x"},
            "action_destination_host_not_allowed",
        ),
        (
            {"kind": "slack", "url": "http://hooks.slack.com/services/x"},
            "action_destination_url_invalid",
        ),
        ({"kind": "zapier", "url": "https://hooks.slack.com/x"}, "action_destination_host_not_allowed"),
        ({"kind": "webhook", "url": "http://127.0.0.1:8000/x"}, "destination_not_allowed"),
        (
            {"kind": "webhook", "url": "http://169.254.169.254/latest/meta-data"},
            "destination_not_allowed",
        ),
        ({"kind": "n8n", "url": "http://10.0.0.5/webhook/x"}, "destination_not_allowed"),
        ({"kind": "webhook", "url": "http://localhost/x"}, "destination_not_allowed"),
        ({"kind": "webhook", "url": "ftp://example.com/x"}, "action_destination_url_invalid"),
        (
            {"kind": "webhook", "url": "https://user:pw@example.com/x"},
            "action_destination_url_invalid",
        ),
        ({"kind": "webhook", "url": None}, "action_destination_url_required"),
        ({"kind": "carrier-pigeon", "url": "https://example.com"}, "action_destination_kind_unknown"),
    ]
    for body, code in cases:
        r = _dest(w, **body)
        assert r.status_code == 422, (body, r.text)
        assert r.json()["code"] == code, (body, r.json())
    assert _dest(w, kind="make", url="https://hook.eu1.make.com/abc").status_code == 201
    assert _dest(w, kind="zapier", url=ZAP).status_code == 201


def test_webhook_destination_generates_a_signing_secret_once(world):
    w = world
    r = _dest(w, kind="webhook", url="https://example.com/hook")
    secret = r.json()["signing_secret"]
    assert secret.startswith("whsec_") and r.json()["has_secret"] is True
    again = w.client.get(f"/api/v1/action-destinations/{r.json()['id']}", headers=w.h("admin"))
    assert "signing_secret" not in again.json() and secret not in again.text
    # editing the address keeps the secret
    p = w.client.patch(
        f"/api/v1/action-destinations/{r.json()['id']}",
        headers=w.h("admin"),
        json={"url": "https://example.com/other"},
    )
    assert p.status_code == 200 and "signing_secret" not in p.json()
    mine = _dest(w, kind="n8n", url="https://n8n.example.com/webhook/1", secret="my-own-secret-123")
    assert "signing_secret" not in mine.json()


def test_roles_on_destinations_and_rules(setup, net):
    w, dep, _ds = setup
    assert _dest(w, who="editor").status_code == 403
    assert _dest(w, who="wsviewer").status_code == 403
    d = _dest(w, who="wsadmin").json()["id"]
    assert (
        w.client.patch(
            f"/api/v1/action-destinations/{d}", headers=w.h("editor"), json={"name": "x"}
        ).status_code
        == 403
    )
    assert w.client.delete(f"/api/v1/action-destinations/{d}", headers=w.h("editor")).status_code == 403
    assert (
        w.client.post(f"/api/v1/action-destinations/{d}/test", headers=w.h("editor")).status_code == 403
    )
    assert w.client.get(f"/api/v1/action-destinations/{d}", headers=w.h("outsider")).status_code == 403
    # editors write rules, viewers read them
    assert _rule(w, dep, d, who="wsviewer").status_code == 403
    r = _rule(w, dep, d, who="editor")
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert (
        w.client.get(f"/api/v1/deployments/{dep}/action-rules", headers=w.h("wsviewer")).status_code
        == 200
    )
    for method, path, extra in (
        ("patch", f"/api/v1/action-rules/{rid}", {"json": {}}),
        ("post", f"/api/v1/action-rules/{rid}/test", {}),
        ("delete", f"/api/v1/action-rules/{rid}", {}),
    ):
        assert getattr(w.client, method)(path, headers=w.h("wsviewer"), **extra).status_code == 403
    assert w.client.get(f"/api/v1/action-rules/{rid}", headers=w.h("outsider")).status_code == 403


def test_demo_accounts_cannot_write_actions():
    from pycaret_server import demo

    for method, path in (
        ("POST", "/workspaces/{workspace_id}/action-destinations"),
        ("PATCH", "/action-destinations/{destination_id}"),
        ("DELETE", "/action-destinations/{destination_id}"),
        ("POST", "/action-destinations/{destination_id}/test"),
        ("POST", "/deployments/{deployment_ref}/action-rules"),
        ("PATCH", "/action-rules/{rule_id}"),
        ("DELETE", "/action-rules/{rule_id}"),
        ("POST", "/action-rules/{rule_id}/test"),
        ("POST", "/action-deliveries/{delivery_id}/retry"),
    ):
        assert demo.route_restriction(method, "/api/v1" + path), (method, path)
    assert demo.route_restriction("GET", "/api/v1/actions/catalog") is None


def test_caps_on_destinations_and_rules(setup, monkeypatch):
    w, dep, _ds = setup
    monkeypatch.setenv("PYCARET_ACTIONS_MAX_DESTINATIONS_PER_WORKSPACE", "2")
    monkeypatch.setenv("PYCARET_ACTIONS_MAX_RULES_PER_WORKSPACE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    a = _dest(w).json()["id"]
    assert _dest(w, name="two").status_code == 201
    over = _dest(w, name="three")
    assert over.status_code == 409 and over.json()["code"] == "action_destination_limit"
    assert _rule(w, dep, a).status_code == 201
    over = _rule(w, dep, a, name="second")
    assert over.status_code == 409 and over.json()["code"] == "action_rule_limit"


def test_rule_validation_and_cascade(setup):
    w, dep, ds = setup
    d = _dest(w).json()["id"]
    assert _rule(w, dep, "nope").json()["code"] == "action_destination_missing"
    assert (
        _rule(w, dep, d, condition={"schedule_id": "nope"}).json()["code"] == "action_schedule_missing"
    )
    assert _rule(w, dep, d, template="{{secret}}").json()["code"] == "action_template_unknown_field"
    assert _rule(w, dep, d, trigger="run.failed").json()["code"] == "action_trigger_unknown"
    assert _rule(w, dep, d, sample_rows=11).status_code == 422
    sid = _create(w, dep, ds).json()["id"]
    ok = _rule(w, dep, d, condition={"schedule_id": sid, "min_rows": 2}, template="{{count}} rows")
    assert ok.status_code == 201, ok.text
    assert ok.json()["destination"]["name"] == "Slack sales" and ok.json()["template"] == "{{count}} rows"
    # patch re-validates; changing the trigger drops the old condition
    p = w.client.patch(
        f"/api/v1/action-rules/{ok.json()['id']}",
        headers=w.h("admin"),
        json={"trigger": "drift.alert", "enabled": False},
    )
    assert p.status_code == 200 and p.json()["condition"] == {} and p.json()["enabled"] is False
    # deleting the destination deletes its rules
    assert w.client.delete(f"/api/v1/action-destinations/{d}", headers=w.h("admin")).status_code == 204
    assert w.client.get(f"/api/v1/deployments/{dep}/action-rules", headers=w.h("admin")).json()["items"] == []


def test_catalog(world):
    w = world
    c = w.client.get("/api/v1/actions/catalog", headers=w.h("viewer")).json()
    assert c["triggers"] == ["prediction.completed", "drift.alert", "retrain.finished", "deployment.error"]
    assert {"slack", "telegram", "zapier", "make", "n8n", "webhook", "email", "teams", "pagerduty"} == set(c["kinds"])
    assert c["signature"]["header"] == "X-Mlflow-Signature" and c["limits"]["attempts"] == 3
    assert c["samples"]["prediction.completed"]["sample"][0]["customer_id"]
    assert w.client.get("/api/v1/actions/catalog").status_code in (401, 403)


# ------------------------------------------------------------------ firing


def test_scheduled_prediction_fires_a_rule_with_a_signed_compact_payload(setup, net):
    w, dep, ds = setup
    made = _dest(w, kind="webhook", url="https://example.com/hook").json()
    d, secret = made["id"], made["signing_secret"]
    r = _rule(w, dep, d, sample_rows=3).json()
    # a second rule that must not fire (needs more rows than exist)
    _rule(
        w,
        dep,
        d,
        name="never",
        condition={"column": "probability_1", "op": ">=", "value": 0, "min_rows": 500},
    )
    sid = _create(w, dep, ds, output={"id_columns": ["customer"]}).json()["id"]
    run = _run(w, sid)
    assert run["status"] == "succeeded"
    assert len(net.calls) == 1
    call = net.calls[0]
    assert call["url"] == "https://example.com/hook"
    sig = hmac.new(secret.encode(), call["body"], hashlib.sha256).hexdigest()
    assert call["headers"]["X-Mlflow-Signature"] == sig
    body = net.json()
    assert body["event"] == "prediction.completed" and body["delivery_id"]
    data = body["data"]
    assert data["matched_rows"] == 30 and data["rule"]["id"] == r["id"] and data["test"] is False
    assert len(data["sample"]) == 3, "only a few rows, never the table"
    assert data["download_url"].endswith(f"/prediction-runs/{run['id']}/download")
    assert len(call["body"]) < 16 * 1024
    logs = _deliveries(w, dep)
    assert len(logs) == 1 and logs[0]["status"] == "sent" and logs[0]["attempts"] == 1
    assert "sample" not in json.dumps(logs[0]) and logs[0]["http_status"] == 200


def test_rule_is_quiet_when_the_condition_is_not_met_or_the_column_is_gone(setup, net):
    w, dep, ds = setup
    d = _dest(w).json()["id"]
    _rule(w, dep, d, name="high", condition={"column": "probability_1", "op": ">", "value": 5})
    _rule(w, dep, d, name="ghost", condition={"column": "no_such_column", "op": ">", "value": 1})
    sid = _create(w, dep, ds).json()["id"]
    _run(w, sid)
    assert net.calls == []
    logs = _deliveries(w, dep)
    assert [(x["rule_name"], x["status"], x["error_code"]) for x in logs] == [
        ("ghost", "skipped", "action_column_missing")
    ]
    assert logs[0]["retryable"] is False


def test_slack_message_is_escaped_and_has_no_rows(setup, net):
    w, dep, ds = setup
    d = _dest(w).json()["id"]
    _rule(
        w, dep, d, name="<!channel> VIP & co", template="{{rule}} -> {{count}} at {{deployment}} {{link}}"
    )
    sid = _create(w, dep, ds).json()["id"]
    _run(w, sid)
    sent = net.json()
    assert sent["link_names"] == 0
    assert sent["text"].startswith("&lt;!channel&gt; VIP &amp; co -&gt; ")
    assert "c1" not in sent["text"], "customer data never goes into a chat message"
    assert net.calls[0]["url"] == SLACK


def test_telegram_sends_plain_text_to_the_bot_api_and_never_logs_the_token(setup, net, caplog):
    w, dep, ds = setup
    d = _dest(w, name="Bot", kind="telegram", url=None, bot_token=TOKEN, chat_id="@mychannel").json()["id"]
    _rule(w, dep, d)
    caplog.set_level(logging.DEBUG)
    sid = _create(w, dep, ds).json()["id"]
    _run(w, sid)
    call = net.calls[0]
    assert call["url"] == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    sent = json.loads(call["body"])
    assert sent["chat_id"] == "@mychannel" and "parse_mode" not in sent
    assert sent["text"].startswith("Churn alert")
    assert TOKEN not in caplog.text
    assert TOKEN not in json.dumps(_deliveries(w, dep))


def test_failed_sends_never_store_the_url_or_the_token(setup, net, caplog):
    w, dep, ds = setup
    d = _dest(w, name="Bot", kind="telegram", url=None, bot_token=TOKEN, chat_id="42").json()["id"]
    _rule(w, dep, d)
    leaky = httpx.ConnectError(f"cannot reach https://api.telegram.org/bot{TOKEN}/sendMessage")
    net.answers = [leaky, leaky, leaky]
    caplog.set_level(logging.DEBUG)
    _run(w, _create(w, dep, ds).json()["id"])
    assert len(net.calls) == 3, "three attempts"
    log = _deliveries(w, dep)[0]
    assert log["status"] == "failed" and log["error_code"] == "action_unreachable"
    assert log["attempts"] == 3
    assert TOKEN not in json.dumps(log) and TOKEN not in caplog.text
    from pycaret_server.db import ActionDelivery
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        for r in db.query(ActionDelivery).all():
            assert TOKEN not in json.dumps([r.error_params, r.payload, r.error_code])


def test_retry_with_backoff_only_on_transient_errors(setup, net):
    w, dep, ds = setup
    d = _dest(w).json()["id"]
    _rule(w, dep, d)
    net.answers = [503, 429, 200]
    _run(w, _create(w, dep, ds).json()["id"])
    assert len(net.calls) == 3
    assert _deliveries(w, dep)[0]["status"] == "sent" and _deliveries(w, dep)[0]["attempts"] == 3
    net.calls.clear()
    net.answers = [404]
    _run(w, _create(w, dep, ds, name="second").json()["id"])
    assert len(net.calls) == 1, "a 4xx answer is final"
    top = _deliveries(w, dep)[0]
    assert top["status"] == "failed" and top["error_code"] == "action_http_error"
    assert top["error_params"]["status"] == 404 and top["http_status"] == 404


def test_blocked_address_at_send_time_is_not_retried(setup, net):
    w, dep, ds = setup
    from pycaret_server.security.egress import EgressBlockedError

    d = _dest(w, kind="webhook", url="https://example.com/hook").json()["id"]
    _rule(w, dep, d)
    net.answers = [EgressBlockedError("10.0.0.1 is private")]
    _run(w, _create(w, dep, ds).json()["id"])
    assert len(net.calls) == 1
    log = _deliveries(w, dep)[0]
    assert log["error_code"] == "action_blocked" and "10.0.0.1" not in json.dumps(log)


def test_manual_retry_resends_the_stored_message(setup, net):
    w, dep, ds = setup
    d = _dest(w).json()["id"]
    _rule(w, dep, d)
    net.answers = [500, 500, 500]
    _run(w, _create(w, dep, ds).json()["id"])
    log = _deliveries(w, dep)[0]
    assert log["status"] == "failed" and log["retryable"] is True
    url = f"/api/v1/action-deliveries/{log['id']}/retry"
    assert w.client.post(url, headers=w.h("wsviewer")).status_code == 403
    r = w.client.post(url, headers=w.h("editor"))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sent" and r.json()["attempts"] == 4 and r.json()["id"] == log["id"]
    again = w.client.post(url, headers=w.h("editor"))
    assert again.status_code == 409 and again.json()["code"] == "action_already_sent"


def test_test_event_is_flagged_and_sample_rows_follow_the_rule(setup, net):
    w, dep, _ds = setup
    made = _dest(w, kind="n8n", url="https://n8n.example.com/webhook/1").json()
    rid = _rule(w, dep, made["id"], sample_rows=1).json()["id"]
    r = w.client.post(f"/api/v1/action-rules/{rid}/test", headers=w.h("editor"))
    assert r.status_code == 200, r.text
    assert r.json()["is_test"] is True and r.json()["status"] == "sent"
    body = net.json()
    assert body["data"]["test"] is True and len(body["data"]["sample"]) == 1
    assert net.calls[0]["headers"]["X-Mlflow-Signature"]
    # a test does not count as "fired"
    rule = w.client.get(f"/api/v1/action-rules/{rid}", headers=w.h("admin")).json()
    assert rule["last_fired_at"] is None


def test_destination_test_answers_with_the_outcome(setup, net):
    w, dep, _ds = setup
    d = _dest(w).json()["id"]
    ok = w.client.post(f"/api/v1/action-destinations/{d}/test", headers=w.h("admin"))
    assert ok.json() == {"ok": True, "error_code": None, "error_params": {}, "http_status": 200}
    net.answers = [403]
    bad = w.client.post(f"/api/v1/action-destinations/{d}/test", headers=w.h("admin")).json()
    assert bad["ok"] is False and bad["error_code"] == "action_http_error" and bad["http_status"] == 403
    assert len(net.calls) == 2, "a test is a single attempt"


def test_test_sends_are_rate_limited(setup, net, monkeypatch):
    w, dep, _ds = setup
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ACTIONS_TEST_USER", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    d = _dest(w).json()["id"]
    codes = [
        w.client.post(f"/api/v1/action-destinations/{d}/test", headers=w.h("admin")).status_code
        for _ in range(3)
    ]
    assert codes == [200, 200, 429]


def test_hourly_caps_log_a_skipped_delivery(setup, net, monkeypatch):
    w, dep, ds = setup
    monkeypatch.setenv("PYCARET_ACTIONS_MAX_DELIVERIES_PER_HOUR_PER_RULE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    d = _dest(w).json()["id"]
    _rule(w, dep, d)
    sid = _create(w, dep, ds).json()["id"]
    _run(w, sid)
    _run(w, sid)
    assert len(net.calls) == 1
    logs = _deliveries(w, dep)
    assert [(x["status"], x["error_code"]) for x in logs] == [
        ("skipped", "action_rate_limited"),
        ("sent", None),
    ]
    skipped = _deliveries(w, dep, status="skipped")[0]
    assert skipped["retryable"] is False
    r = w.client.post(f"/api/v1/action-deliveries/{skipped['id']}/retry", headers=w.h("editor"))
    assert r.status_code == 409 and r.json()["code"] == "action_retry_capped"
    assert len(net.calls) == 1


def test_cooldown_between_messages(setup, net):
    w, dep, ds = setup
    d = _dest(w).json()["id"]
    _rule(w, dep, d, cooldown_minutes=60)
    sid = _create(w, dep, ds).json()["id"]
    _run(w, sid)
    _run(w, sid)
    assert len(net.calls) == 1 and len(_deliveries(w, dep)) == 1


def test_rule_of_another_schedule_or_disabled_does_not_fire(setup, net):
    w, dep, ds = setup
    d = _dest(w).json()["id"]
    other = _create(w, dep, ds, name="other").json()["id"]
    _rule(w, dep, d, name="only other", condition={"schedule_id": other, "min_rows": 1})
    _rule(w, dep, d, name="off", enabled=False)
    off_dest = _dest(w, name="muted", enabled=False).json()["id"]
    _rule(w, dep, off_dest, name="muted rule")
    _run(w, _create(w, dep, ds, name="mine").json()["id"])
    assert net.calls == []


def test_failed_run_fires_deployment_error_rules_once(setup, net):
    w, dep, ds = setup
    d = _dest(w).json()["id"]
    _rule(w, dep, d, name="errors", trigger="deployment.error", condition={})
    _rule(w, dep, d, name="success only")  # prediction.completed: quiet on failure
    # a webhook of the workspace that listens to the failure too: no double dispatch
    w.client.post(
        f"/api/v1/workspaces/{w.ws}/webhooks",
        headers=w.h("admin"),
        json={"url": "https://hooks.example.test/x", "event_types": ["prediction.failed"]},
    )
    sid = _create(w, dep, ds, delivery={"webhook": {"enabled": True}}).json()["id"]
    # break the data source so the run fails
    from pycaret_server.db import PredictionSchedule
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(PredictionSchedule, sid).data_source_id = None
        db.commit()
    run = _run(w, sid)
    assert run["status"] == "failed"
    texts = [json.loads(c["body"])["text"] for c in net.calls if "slack" in c["url"]]
    assert len(texts) == 1 and texts[0].startswith("errors: error:")


def test_drift_and_retrain_events_feed_their_rules(setup, net):
    w, dep, _ds = setup
    d = _dest(w).json()["id"]
    _rule(w, dep, d, name="drift", trigger="drift.alert", condition={"min_psi": 0.3})
    _rule(
        w, dep, d, name="retrain", trigger="retrain.finished", condition={"outcomes": ["promoted"]}
    )
    from pycaret_server.webhooks import fire_event

    base = {"workspace_id": w.ws, "deployment_id": dep}
    fire_event("drift.alert", {**base, "max_psi": 0.1, "breached_features": ["a"]})
    assert net.calls == [], "below the PSI floor"
    fire_event(
        "drift.alert",
        {**base, "max_psi": 0.45, "breached_features": ["a", "b"], "psi_threshold": 0.25},
    )
    assert len(net.calls) == 1
    assert "drift alert: 2 features moved, highest PSI 0.45" in net.json()["text"]
    fire_event("retrain.decision", {**base, "status": "kept"})
    fire_event("retrain.decision", {**base, "status": "pending"})
    assert len(net.calls) == 1
    fire_event("retrain.decision", {**base, "status": "promoted", "reason": "better"})
    assert len(net.calls) == 2 and "retraining finished (promoted)" in net.json()["text"]
    # another deployment's event does not reach these rules
    fire_event("drift.alert", {"workspace_id": w.ws, "deployment_id": "someone-else", "max_psi": 1.0})
    assert len(net.calls) == 2
    # nothing in the event payload must break the caller
    assert dispatch.dispatch_event("drift.alert", {}) == 0


def test_email_destination_goes_only_to_eligible_members(setup, net):
    w, dep, _ds = setup
    ids = [w.ids["editor"]]
    bad = _dest(w, name="mail", kind="email", url=None, user_ids=["not-a-member"])
    assert bad.status_code == 422 and bad.json()["code"] == "action_recipient_not_allowed"
    empty = _dest(w, name="mail", kind="email", url=None, user_ids=[])
    assert empty.json()["code"] == "action_email_recipients_required"
    d = _dest(w, name="mail", kind="email", url=None, user_ids=ids)
    assert d.status_code == 201 and d.json()["hint"] == "1"
    rid = _rule(w, dep, d.json()["id"], template="{{rule}}: {{summary}}").json()["id"]
    SENT.clear()
    r = w.client.post(f"/api/v1/action-rules/{rid}/test", headers=w.h("admin"))
    assert r.json()["status"] == "sent", r.text
    assert len(SENT) == 1 and "editor@example.com" in SENT[0]["to"]
    assert net.calls == []


def test_purge_removes_old_deliveries(setup, net):
    w, dep, _ds = setup
    from datetime import UTC, datetime, timedelta

    d = _dest(w).json()["id"]
    rid = _rule(w, dep, d).json()["id"]
    w.client.post(f"/api/v1/action-rules/{rid}/test", headers=w.h("admin"))
    assert dispatch.purge() == 0
    assert dispatch.purge(datetime.now(UTC) + timedelta(days=31)) == 1
    assert _deliveries(w, dep) == []


def test_redaction_covers_destinations():
    from pycaret_server import redaction

    assert redaction.is_secret_route("/workspaces/w1/action-destinations")
    assert redaction.is_secret_route("/action-destinations/d1")
    assert not redaction.is_secret_route("/action-rules/r1")
    _ = ActionError


# ------------------------------------------------------------------ migration


def test_migration_is_reversible_and_the_single_head(tmp_path, monkeypatch):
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
    assert len(script.get_heads()) == 1  # single head; re-chained on integration (INT20)
    parent = script.get_revision("e4b8d2f6a1c7").down_revision

    url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setenv("ALEMBIC_URL", url)
    engine = sa.create_engine(url)
    mine = {"action_destinations", "action_rules", "action_deliveries"}
    Base.metadata.create_all(
        engine, tables=[t for n, t in Base.metadata.tables.items() if n not in mine]
    )
    command.stamp(cfg, parent)
    command.upgrade(cfg, "e4b8d2f6a1c7")
    assert mine <= set(sa.inspect(engine).get_table_names())
    cols = {c["name"] for c in sa.inspect(engine).get_columns("action_rules")}
    assert {"trigger", "condition", "destination_id", "cooldown_minutes"} <= cols
    command.downgrade(cfg, parent)
    assert not mine & set(sa.inspect(engine).get_table_names())
    command.upgrade(cfg, "e4b8d2f6a1c7")
    _ = (_frame, World, client, make_world, env)


# ------------------------------------------------- review: manual sends obey the same gate


def test_test_and_retry_refuse_a_disabled_destination(setup, net):
    w, dep, ds = setup
    d = _dest(w).json()["id"]
    rid = _rule(w, dep, d).json()["id"]
    net.answers = [500, 500, 500]
    _run(w, _create(w, dep, ds).json()["id"])
    failed = _deliveries(w, dep)[0]
    n = len(net.calls)
    assert w.client.patch(f"/api/v1/action-destinations/{d}", headers=w.h("admin"), json={"enabled": False}).status_code == 200
    t = w.client.post(f"/api/v1/action-rules/{rid}/test", headers=w.h("editor"))
    assert t.status_code == 409 and t.json()["code"] == "action_destination_disabled"
    r = w.client.post(f"/api/v1/action-deliveries/{failed['id']}/retry", headers=w.h("editor"))
    assert r.status_code == 409 and r.json()["code"] == "action_destination_disabled"
    assert len(net.calls) == n


def test_test_and_retry_obey_the_hourly_cap(setup, net, monkeypatch):
    w, dep, ds = setup
    monkeypatch.setenv("PYCARET_ACTIONS_MAX_DELIVERIES_PER_HOUR_PER_RULE", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    d = _dest(w).json()["id"]
    rid = _rule(w, dep, d).json()["id"]
    url = f"/api/v1/action-rules/{rid}/test"
    assert w.client.post(url, headers=w.h("editor")).status_code == 200
    assert w.client.post(url, headers=w.h("editor")).status_code == 200
    over = w.client.post(url, headers=w.h("editor"))
    assert over.status_code == 429 and over.json()["code"] == "action_rate_limited"
    assert len(net.calls) == 2


def test_email_tests_count_toward_the_daily_cap(setup, net, monkeypatch):
    w, dep, _ds = setup
    monkeypatch.setenv("PYCARET_ACTIONS_MAX_EMAILS_PER_DAY_PER_WORKSPACE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    d = _dest(w, name="mail", kind="email", url=None, user_ids=[w.ids["editor"]]).json()["id"]
    rid = _rule(w, dep, d).json()["id"]
    SENT.clear()
    url = f"/api/v1/action-rules/{rid}/test"
    assert w.client.post(url, headers=w.h("editor")).json()["status"] == "sent"
    again = w.client.post(url, headers=w.h("editor"))
    assert again.status_code == 429 and again.json()["code"] == "action_email_limit"
    assert len(SENT) == 1


def test_sample_rows_are_opt_in(setup, net):
    w, dep, _ds = setup
    d = _dest(w).json()["id"]
    assert _rule(w, dep, d).json()["sample_rows"] == 0


def test_slack_template_text_cannot_ping_a_channel():
    out = templating.render("<!channel> <!here> <@U1> {{rule}}", {"rule": "<!everyone>"}, kind="slack")
    assert "<" not in out and ">" not in out
    assert out == "&lt;!channel&gt; &lt;!here&gt; &lt;@U1&gt; &lt;!everyone&gt;"


def test_error_text_is_not_sent_outward(setup, net):
    from pycaret_server.actions import payload

    data = payload.error_data(
        type("R", (), {"name": "r", "id": "1", "deployment_id": "d", "workspace_id": "w", "sample_rows": 0})(),
        type("D", (), {"id": "d", "endpoint_slug": "s", "name": "n", "workspace_id": "w"})(),
        error_code="run_failed",
        error="connect to db.internal.corp:5432 failed",
    )
    assert "error" not in data and data["error_code"] == "run_failed"
    assert "internal" not in json.dumps(data)


def test_an_api_key_cannot_add_or_change_a_destination():
    from pycaret_server.auth.scopes import ROUTE_SCOPE_OVERRIDES, SESSION_ONLY

    only = frozenset({SESSION_ONLY})
    assert ROUTE_SCOPE_OVERRIDES[("POST", "/api/v1/workspaces/{workspace_id}/action-destinations")] == only
    assert ROUTE_SCOPE_OVERRIDES[("PATCH", "/api/v1/action-destinations/{destination_id}")] == only
