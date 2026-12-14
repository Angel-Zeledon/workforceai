"""agents-ship: the MCP tools of published AI agents."""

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


def test_scopes_are_declared():
    assert TOOL_SCOPES["list_published_agents"] == "read"
    assert TOOL_SCOPES["ask_agent"] == "agent"


@respx.mock
def test_list_published_agents_keeps_only_mcp_ones():
    respx.get(f"{API}/workspaces/w1/agent-publications").mock(
        return_value=httpx.Response(200, json=[
            {"alias": "support", "agent_name": "helper", "version": 3, "enabled": True, "mcp": True},
            {"alias": "internal", "agent_name": "x", "version": 1, "enabled": True, "mcp": False},
        ])
    )  # fmt: skip
    out = payload(call("list_published_agents", {"workspace_id": "w1"}))
    assert out["agents"] == [{"alias": "support", "agent": "helper", "version": 3}]


@respx.mock
def test_ask_agent_posts_the_message_and_thread():
    route = respx.post(f"{API}/workspaces/w1/agent-chat/support").mock(
        return_value=httpx.Response(200, json={"status": "succeeded", "content": "42", "run_id": "r1",
                                               "thread": "t1"})
    )  # fmt: skip
    out = payload(
        call(
            "ask_agent", {"workspace_id": "w1", "alias": "support", "message": "hi", "thread": "t1"}
        )
    )
    out.pop("data_notice", None)  # the server marks every result as data
    assert out == {"status": "succeeded", "answer": "42", "run_id": "r1", "thread": "t1"}
    assert json.loads(route.calls[0].request.content) == {"message": "hi", "thread": "t1"}
