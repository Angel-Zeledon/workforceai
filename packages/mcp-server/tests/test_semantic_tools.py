"""bi-depth: the MCP tools of semantic models."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import respx
from mcp.client import Client as MCPClient

from mlflow_es_mcp import ServerConfig, build_server
from mlflow_es_mcp.server import TOOL_SCOPES

BASE = "https://api.test"
API = f"{BASE}/api/v1"
CFG = ServerConfig(base_url=BASE, api_key="pck_stdio", extra_client_kwargs={"max_retries": 0})


def call(name: str, args: dict[str, Any]):
    async def go():
        async with MCPClient(build_server(CFG)) as c:
            return await c.call_tool(name, args)

    return asyncio.run(go())


def payload(result) -> dict[str, Any]:
    assert not result.is_error, result.content
    return result.structured_content or json.loads(result.content[0].text)


def test_scopes():
    assert TOOL_SCOPES["list_semantic_models"] == "read"
    assert TOOL_SCOPES["describe_semantic_model"] == "read"
    assert TOOL_SCOPES["query_semantic_model"] == "read"
    assert TOOL_SCOPES["ask_semantic_model"] == "llm"


@respx.mock
def test_list_and_describe():
    respx.get(f"{API}/workspaces/w1/semantic-models").mock(
        return_value=httpx.Response(200, json={"items": [{"id": "m1", "name": "Shop", "description": "Orders", "current_version": 2}]})
    )
    out = payload(call("list_semantic_models", {"workspace_id": "w1"}))
    assert out["models"] == [{"model_id": "m1", "name": "Shop", "description": "Orders", "version": 2}]
    respx.get(f"{API}/workspaces/w1/semantic-models/m1/ask/schema").mock(
        return_value=httpx.Response(
            200,
            json={
                "entities": [{"key": "orders", "label": "Orders", "columns": [{"name": "region", "role": "dimension"}]}],
                "measures": [{"key": "revenue", "label": "Revenue", "unit": "money", "description": "Sum of price"}],
                "hierarchies": [],
                "llm_available": True,
            },
        )
    )
    d = payload(call("describe_semantic_model", {"workspace_id": "w1", "model_id": "m1"}))
    assert d["entities"][0]["columns"] == [{"column": "region", "role": "dimension"}]
    assert d["measures"][0]["measure"] == "revenue" and d["can_ask_in_words"] is True


@respx.mock
def test_query_sends_the_request():
    route = respx.post(f"{API}/workspaces/w1/semantic-models/m1/query").mock(
        return_value=httpx.Response(
            200,
            json={
                "columns": [{"key": "revenue", "label": "Revenue", "role": "measure", "unit": "money"}],
                "rows": [[1089.0]],
                "row_count": 1,
                "truncated": False,
                "warnings": [],
            },
        )
    )
    out = payload(call("query_semantic_model", {"workspace_id": "w1", "model_id": "m1", "measures": ["revenue"], "limit": 5}))
    sent = json.loads(route.calls[0].request.content)
    assert sent["request"] == {"measures": ["revenue"], "limit": 5}
    assert out["rows"] == [[1089.0]] and out["columns"][0]["label"] == "Revenue"


@respx.mock
def test_ask_returns_request_table_and_sentence():
    respx.post(f"{API}/llm/workspaces/w1/semantic-models/m1/ask").mock(
        return_value=httpx.Response(
            200,
            json={
                "request": {"measures": ["revenue"]},
                "result": {"columns": [{"label": "Revenue"}], "rows": [[1089.0]]},
                "summary": "Revenue is 1089.",
                "error_code": None,
            },
        )
    )
    out = payload(call("ask_semantic_model", {"workspace_id": "w1", "model_id": "m1", "question": "total revenue"}))
    assert out["request"] == {"measures": ["revenue"]} and out["columns"] == ["Revenue"] and out["unanswerable"] is False
    assert out["summary"] == "Revenue is 1089."
