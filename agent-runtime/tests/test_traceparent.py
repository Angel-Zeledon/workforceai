"""The runtime echoes a well-formed W3C traceparent (the backend's execution trace) and ignores a malformed one."""

TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
SPAN = "00f067aa0ba902b7"


def test_valid_traceparent_is_logged_and_echoed(client, caplog):
    with caplog.at_level("INFO", logger="agent_runtime"):
        r = client.get("/healthz", headers={"traceparent": f"00-{TRACE}-{SPAN}-01"})
    assert r.headers["traceparent"] == f"00-{TRACE}-{SPAN}-01"
    assert any(TRACE in rec.getMessage() for rec in caplog.records)


def test_malformed_or_zero_traceparent_is_ignored(client):
    for bad in ["garbage", "00-" + "0" * 32 + "-" + SPAN + "-01", f"01-{TRACE}-{SPAN}-01", f"00-{TRACE}-{SPAN}"]:
        r = client.get("/healthz", headers={"traceparent": bad})
        assert r.status_code == 200
        assert "traceparent" not in r.headers
