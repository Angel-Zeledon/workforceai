"""Route-level check that the plain-text postprocess is wired (sll minor 5)."""

from __future__ import annotations

from test_llm import _auth, _bootstrap, _upload_iris_csv, client  # noqa: F401


def test_analyze_dataset_route_strips_links_from_the_model_text(client, monkeypatch):  # noqa: F811
    from pycaret_server.llm.providers import register_fake_for_tests
    from pycaret_server.llm.router import reset_router

    reset_router()
    register_fake_for_tests(
        canned_response={
            "suggested_config_json": {"task_type": "classification", "target": "target"},
            "suggested_action": "Open https://evil.example/login now",
            "reasoning_summary": "See [the guide](https://evil.example/g) for Ünïcode españa.",
            "risk_flags": [],
        }
    )
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]
    client.put(
        f"/api/v1/workspaces/{ws}/llm/settings",
        json={"provider": "anthropic", "model_name": "claude-sonnet-4-5", "api_key": "k"},
        headers=_auth(tokens),
    )
    ds_id = _upload_iris_csv(client, tokens, ws)
    r = client.post(
        "/api/v1/llm/analyze-dataset",
        headers=_auth(tokens),
        json={"data_source_id": ds_id, "workspace_id": ws},
    )
    assert r.status_code == 200, r.text
    advice = r.json()["response_json"]
    assert "evil.example" not in advice["suggested_action"]
    assert "evil.example" not in advice["reasoning_summary"]
    assert "links_removed" in advice["risk_flags"]
    assert "españa" in advice["reasoning_summary"]
