"""trace_id / input_hash / model_version_id on prediction logs."""

from __future__ import annotations

from types import SimpleNamespace

from pycaret_server.api.deployments import _trace_fields


def _req(headers: dict[str, str]):
    return SimpleNamespace(headers=headers)


D = SimpleNamespace(registered_model_version_id="v-1")
TP = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


def test_traceparent_trace_id_is_used():
    f = _trace_fields(_req({"traceparent": TP}), "req-1", D, [{"a": 1}])
    assert f["trace_id"] == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert f["model_version_id"] == "v-1"


def test_falls_back_to_request_id_on_bad_or_zero_header():
    for bad in ("", "garbage", "00-" + "0" * 32 + "-00f067aa0ba902b7-01", "00-zz-1-2"):
        assert _trace_fields(_req({"traceparent": bad}), "req-1", D, [])["trace_id"] == "req-1"


def test_input_hash_is_stable_and_order_insensitive_on_keys():
    a = _trace_fields(_req({}), "r", D, [{"a": 1, "b": 2}])["input_hash"]
    b = _trace_fields(_req({}), "r", D, [{"b": 2, "a": 1}])["input_hash"]
    c = _trace_fields(_req({}), "r", D, [{"a": 1, "b": 3}])["input_hash"]
    assert a == b and a != c and len(a) == 64
