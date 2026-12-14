"""Traces, assessments, prompts and OTLP through the open MLflow REST protocol (no mlflow install).

The official client is checked separately by ``handoff/testrig/conformance`` inside a throwaway image.
"""

from __future__ import annotations

import base64
import json
import os
import time

import pytest
from test_tracking import API, World, client  # noqa: F401
from test_tracking_compat import _bearer_key

M2 = "/api/2.0/mlflow"
M3 = "/api/3.0/mlflow"


@pytest.fixture
def w(client) -> World:  # noqa: F811
    return World(client)


def _b64(hexid: str) -> str:
    return base64.b64encode(bytes.fromhex(hexid)).decode()


def _experiment(w: World, h: dict[str, str], name: str = "agents") -> str:
    r = w.c.post(f"{M2}/experiments/create", json={"name": name}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()["experiment_id"]


def _start(w: World, h, eid: str, tid_hex: str, **extra):
    info = {
        "trace_id": f"tr-{tid_hex}",
        "trace_location": {"type": "MLFLOW_EXPERIMENT", "mlflow_experiment": {"experiment_id": eid}},
        "request_time": "2026-12-14T10:00:00.000Z",
        "execution_duration": "0.250s",
        "state": "OK",
        "trace_metadata": {"mlflow.trace.session": "s1"},
        "tags": {"mlflow.traceName": "answer"},
        "request_preview": '{"q": "hi"}',
        "response_preview": "hello",
        **extra,
    }
    return w.c.post(f"{M3}/traces", json={"trace": {"trace_info": info}}, headers=h)


def _spans_doc(tid_hex: str) -> dict:
    root, child = os.urandom(8).hex(), os.urandom(8).hex()
    t0 = time.time_ns()
    return {
        "spans": [
            {
                "trace_id": _b64(tid_hex),
                "span_id": _b64(root),
                "parent_span_id": None,
                "name": "agent",
                "start_time_unix_nano": t0,
                "end_time_unix_nano": t0 + 200_000_000,
                "status": {"code": "STATUS_CODE_OK", "message": ""},
                "events": [],
                "attributes": {
                    "mlflow.spanType": json.dumps("AGENT"),
                    "mlflow.spanInputs": json.dumps({"q": "hi"}),
                    "mlflow.spanOutputs": json.dumps("hello"),
                },
            },
            {
                "trace_id": _b64(tid_hex),
                "span_id": _b64(child),
                "parent_span_id": _b64(root),
                "name": "llm",
                "start_time_unix_nano": t0 + 1000,
                "end_time_unix_nano": t0 + 150_000_000,
                "status": {"code": "STATUS_CODE_OK", "message": ""},
                "events": [],
                "attributes": {
                    "mlflow.spanType": json.dumps("LLM"),
                    "mlflow.llm.model": json.dumps("gpt-x"),
                    "mlflow.chat.tokenUsage": json.dumps({"input_tokens": 11, "output_tokens": 7, "total_tokens": 18}),
                },
            },
        ]
    }


def test_trace_lifecycle_v3(w: World) -> None:
    h = _bearer_key(w, ("write",))
    eid = _experiment(w, h)
    tid = os.urandom(16).hex()
    r = _start(w, h, eid, tid)
    assert r.status_code == 200, r.text
    info = r.json()["trace"]["trace_info"]
    assert info["trace_id"] == f"tr-{tid}" and info["state"] == "OK"
    loc = info["tags"]["mlflow.artifactLocation"]
    assert loc == f"mlflow-artifacts:/{eid}/traces/tr-{tid}/artifacts"
    # a second call with the same id updates, never duplicates
    assert _start(w, h, eid, tid, state="ERROR").json()["trace"]["trace_info"]["state"] == "ERROR"

    art = f"/api/2.0/mlflow-artifacts/artifacts/{eid}/traces/tr-{tid}/artifacts/traces.json"
    up = w.c.put(art, content=json.dumps(_spans_doc(tid)).encode(), headers={**h, "Content-Type": "application/octet-stream"})
    assert up.status_code == 200, up.text
    back = w.c.get(art, headers=h)
    assert back.status_code == 200, back.text
    spans = back.json()["spans"]
    assert sorted(s["name"] for s in spans) == ["agent", "llm"]
    llm = next(s for s in spans if s["name"] == "llm")
    assert json.loads(llm["attributes"]["mlflow.spanType"]) == "LLM"
    assert json.loads(llm["attributes"]["mlflow.chat.tokenUsage"])["input_tokens"] == 11

    got = w.c.get(f"{M3}/traces/tr-{tid}", headers=h).json()["trace"]["trace_info"]
    assert got["request_preview"] == '{"q": "hi"}'

    # it is a normal GenAI trace too
    ex = w.c.get(f"{API}/workspaces/{w.ws}/genai/traces", headers=w.admin).json()
    assert any(t["trace_id"] == tid for t in (ex["items"] if isinstance(ex, dict) else ex))


def test_search_tags_assessments_delete(w: World) -> None:
    h = _bearer_key(w, ("write",))
    eid = _experiment(w, h)
    ids = [os.urandom(16).hex() for _ in range(3)]
    for i, t in enumerate(ids):
        assert _start(w, h, eid, t, tags={"mlflow.traceName": f"n{i}"}).status_code == 200
    s = w.c.post(f"{M3}/traces/search", json={"locations": [{"type": "MLFLOW_EXPERIMENT", "mlflow_experiment": {"experiment_id": eid}}], "max_results": 2}, headers=h)
    assert s.status_code == 200, s.text
    assert len(s.json()["traces"]) == 2 and s.json().get("next_page_token")
    nxt = w.c.post(f"{M3}/traces/search", json={"locations": [{"type": "MLFLOW_EXPERIMENT", "mlflow_experiment": {"experiment_id": eid}}], "max_results": 2, "page_token": s.json()["next_page_token"]}, headers=h)
    assert len(nxt.json()["traces"]) == 1

    tag = w.c.patch(f"{M3}/traces/tr-{ids[0]}/tags", json={"key": "team", "value": "a"}, headers=h)
    assert tag.status_code == 200, tag.text
    f = w.c.post(f"{M3}/traces/search", json={"locations": [{"type": "MLFLOW_EXPERIMENT", "mlflow_experiment": {"experiment_id": eid}}], "filter": "tags.team = 'a'"}, headers=h)
    assert [t["trace_id"] for t in f.json()["traces"]] == [f"tr-{ids[0]}"]
    bad = w.c.post(f"{M3}/traces/search", json={"experiment_ids": [eid], "filter": "nonsense = 1"}, headers=h)
    assert bad.status_code == 400 and bad.json()["error_code"] == "INVALID_PARAMETER_VALUE"
    assert w.c.request("DELETE", f"{M3}/traces/tr-{ids[0]}/tags", params={"key": "team"}, headers=h).status_code == 200

    a = w.c.post(f"{M3}/traces/tr-{ids[0]}/assessments", json={"assessment": {"assessment_name": "quality", "source": {"source_type": "HUMAN", "source_id": "me"}, "feedback": {"value": 0.9}, "rationale": "good"}}, headers=h)
    assert a.status_code == 200, a.text
    aid = a.json()["assessment"]["assessment_id"]
    upd = w.c.patch(f"{M3}/traces/tr-{ids[0]}/assessments/{aid}", json={"assessment": {"feedback": {"value": 0.5}}, "update_mask": "feedback"}, headers=h)
    assert upd.json()["assessment"]["feedback"]["value"] == 0.5
    info = w.c.get(f"{M3}/traces/tr-{ids[0]}", headers=h).json()["trace"]["trace_info"]
    assert [x["assessment_name"] for x in info["assessments"]] == ["quality"]
    assert w.c.delete(f"{M3}/traces/tr-{ids[0]}/assessments/{aid}", headers=h).status_code == 200

    d = w.c.post(f"{M2}/traces/delete-traces", json={"experiment_id": eid, "request_ids": [f"tr-{ids[1]}"]}, headers=h)
    assert d.json() == {"traces_deleted": 1}
    assert w.c.get(f"{M3}/traces/tr-{ids[1]}", headers=h).status_code == 404


def test_legacy_v2_flow(w: World) -> None:
    h = _bearer_key(w, ("write",))
    eid = _experiment(w, h)
    st = w.c.post(f"{M2}/traces", json={"experiment_id": eid, "timestamp_ms": 1_800_000_000_000, "request_metadata": [{"key": "mlflow.user", "value": "u"}], "tags": [{"key": "mlflow.traceName", "value": "old"}]}, headers=h)
    assert st.status_code == 200, st.text
    info = st.json()["trace_info"]
    rid = info["request_id"]
    end = w.c.patch(f"{M2}/traces/{rid}", json={"timestamp_ms": 1_800_000_000_500, "status": "OK"}, headers=h)
    assert end.json()["trace_info"]["execution_time_ms"] == 500
    g = w.c.get(f"{M2}/traces/{rid}/info", headers=h).json()["trace_info"]
    assert g["status"] == "OK" and g["experiment_id"] == eid
    lst = w.c.get(f"{M2}/traces", params={"experiment_ids": eid}, headers=h).json()
    assert [t["request_id"] for t in lst["traces"]] == [rid]


def test_a_read_key_cannot_write_and_other_workspaces_are_hidden(w: World) -> None:
    hw = _bearer_key(w, ("write",))
    hr = _bearer_key(w, ("read",))
    eid = _experiment(w, hw)
    tid = os.urandom(16).hex()
    assert _start(w, hr, eid, tid).status_code == 403
    assert _start(w, hw, eid, tid).status_code == 200
    assert w.c.get(f"{M3}/traces/tr-{tid}", headers=hr).status_code == 200
    assert w.c.post(f"{M3}/traces/search", json={"experiment_ids": [eid]}, headers=hr).status_code == 200
    assert w.c.get(f"{M3}/traces/tr-{os.urandom(16).hex()}", headers=hw).status_code == 404


def test_otlp_at_v1_goes_to_the_experiment(w: World) -> None:
    h = _bearer_key(w, ("track",))
    eid = _experiment(w, h)
    tid, sid = os.urandom(16).hex(), os.urandom(8).hex()
    now = time.time_ns()
    body = {"resourceSpans": [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "app"}}]}, "scopeSpans": [{"spans": [{
        "traceId": tid, "spanId": sid, "name": "chat m", "startTimeUnixNano": str(now), "endTimeUnixNano": str(now + 4_000_000),
        "attributes": [{"key": "gen_ai.operation.name", "value": {"stringValue": "chat"}}, {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "5"}}]}]}]}]}
    r = w.c.post("/v1/traces", json=body, headers={**h, "x-mlflow-experiment-id": eid})
    assert r.status_code == 200, r.text
    found = w.c.get(f"{M2}/traces", params={"experiment_ids": eid}, headers=h).json()["traces"]
    assert [t["request_id"] for t in found] == [f"tr-{tid}"]
    # metrics and logs are accepted and dropped
    assert w.c.post("/v1/metrics", json={}, headers=h).status_code == 200
    assert w.c.post("/v1/logs", json={}, headers=h).status_code == 200


def _reg(w: World, h, path: str, body=None, method="post"):
    return w.c.request(method.upper(), f"{M2}/{path}", json=body if method != "get" else None, params=body if method == "get" else None, headers=h)


def test_prompt_registry_through_registered_model_routes(w: World) -> None:
    h = _bearer_key(w, ("write",))
    n = "support-reply"
    assert _reg(w, h, "registered-models/get", {"name": n}, "get").status_code == 404
    c = _reg(w, h, "registered-models/create", {"name": n, "description": "d", "tags": [{"key": "mlflow.prompt.is_prompt", "value": "true"}]})
    assert c.status_code == 200, c.text
    v1 = _reg(w, h, "model-versions/create", {"name": n, "source": "dummy", "description": "first", "tags": [
        {"key": "mlflow.prompt.is_prompt", "value": "true"}, {"key": "mlflow.prompt.text", "value": "Hi {{name}}"}, {"key": "owner", "value": "ana"}]})
    assert v1.status_code == 200, v1.text
    mv = v1.json()["model_version"]
    tags = {t["key"]: t["value"] for t in mv["tags"]}
    assert mv["version"] == "1" and tags["mlflow.prompt.text"] == "Hi {{name}}" and tags["owner"] == "ana"
    # the same content is not a new version
    again = _reg(w, h, "model-versions/create", {"name": n, "source": "dummy", "tags": [{"key": "mlflow.prompt.text", "value": "Hi {{name}}"}]})
    assert again.json()["model_version"]["version"] == "1"
    v2 = _reg(w, h, "model-versions/create", {"name": n, "source": "dummy", "tags": [{"key": "mlflow.prompt.text", "value": "Hello {{name}}!"}]})
    assert v2.json()["model_version"]["version"] == "2"
    assert _reg(w, h, "registered-models/alias", {"name": n, "alias": "production", "version": "1"}).status_code == 200
    al = _reg(w, h, "registered-models/alias", {"name": n, "alias": "production"}, "get")
    assert al.json()["model_version"]["version"] == "1"
    got = _reg(w, h, "model-versions/get", {"name": n, "version": "2"}, "get").json()["model_version"]
    assert {t["key"]: t["value"] for t in got["tags"]}["mlflow.prompt.text"] == "Hello {{name}}!"
    s = _reg(w, h, "registered-models/search", {"filter": "tags.`mlflow.prompt.is_prompt` = 'true'"}, "get").json()
    assert [m["name"] for m in s["registered_models"]] == [n]
    assert s["registered_models"][0]["aliases"] == [{"alias": "production", "version": "1"}]
    vs = _reg(w, h, "model-versions/search", {"filter": f"name = '{n}'"}, "get").json()
    assert [v["version"] for v in vs["model_versions"]] == ["2", "1"]
    assert _reg(w, h, "model-versions/set-tag", {"name": n, "version": "1", "key": "stage", "value": "draft"}).status_code == 200
    one = _reg(w, h, "model-versions/get", {"name": n, "version": "1"}, "get").json()["model_version"]
    assert {t["key"]: t["value"] for t in one["tags"]}["stage"] == "draft"
    # it is the same prompt the GenAI registry shows
    lst = w.c.get(f"{API}/workspaces/{w.ws}/genai/prompts", headers=w.admin).json()
    assert n in json.dumps(lst)
    # ordinary registered models do not show up as prompts
    _reg(w, h, "registered-models/create", {"name": "churn"})
    s2 = _reg(w, h, "registered-models/search", {"filter": "tags.`mlflow.prompt.is_prompt` = 'true'"}, "get").json()
    assert [m["name"] for m in s2["registered_models"]] == [n]
    assert _reg(w, h, "model-versions/delete", {"name": n, "version": "2"}, "delete").status_code == 200
    assert _reg(w, h, "registered-models/delete", {"name": n}, "delete").status_code == 200
    assert _reg(w, h, "registered-models/get", {"name": n}, "get").status_code == 404


def test_a_bad_prompt_name_is_a_protocol_error(w: World) -> None:
    h = _bearer_key(w, ("write",))
    r = _reg(w, h, "registered-models/create", {"name": "Bad Name", "tags": [{"key": "mlflow.prompt.is_prompt", "value": "true"}]})
    assert r.status_code == 400 and r.json()["error_code"] == "INVALID_PARAMETER_VALUE"
