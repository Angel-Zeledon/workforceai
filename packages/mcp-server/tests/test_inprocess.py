"""In-process ASGI transport: the API sees the original caller, not loopback."""

from __future__ import annotations

import anyio
import anyio.to_thread
import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from mlflow_es_mcp.inprocess import InProcessASGITransport


async def echo(request: Request) -> JSONResponse:
    body = await request.body()
    return JSONResponse(
        {
            "client": request.client.host if request.client else None,
            "xff": request.headers.get("x-forwarded-for"),
            "key": request.headers.get("x-pycaret-key"),
            "body": body.decode(),
        },
        status_code=201,
    )


APP = Starlette(routes=[Route("/api/v1/echo", echo, methods=["POST"])])


def test_forwards_peer_and_forwarded_headers_from_a_worker_thread():
    transport = InProcessASGITransport(
        APP, client=("203.0.113.7", 51000), forwarded_headers={"x-forwarded-for": "198.51.100.2"}
    )

    def work() -> httpx.Response:
        with httpx.Client(transport=transport, base_url="http://api.internal") as c:
            return c.post("/api/v1/echo", headers={"X-PyCaret-Key": "pck_k"}, content=b"hi")

    async def main() -> httpx.Response:
        return await anyio.to_thread.run_sync(work)

    resp = anyio.run(main)
    assert resp.status_code == 201
    assert resp.json() == {
        "client": "203.0.113.7",
        "xff": "198.51.100.2",
        "key": "pck_k",
        "body": "hi",
    }
