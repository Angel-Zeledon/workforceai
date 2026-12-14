"""Provider-hosted fine-tuning through an OpenAI-compatible gateway provider.

Uses the workspace's gateway provider (its key, its egress-checked base URL). Only the
``/files`` and ``/fine_tuning/jobs`` calls of the OpenAI protocol are made; provider text is
never shown to users (only a code), because a custom provider URL may be anyone's server.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
from fastapi import status

from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints.upstream import ProviderRT, guarded_async_client

TERMINAL_OK = "succeeded"
TERMINAL_BAD = ("failed", "cancelled")
MAX_REPLY = 1_000_000


def make_client() -> httpx.AsyncClient:
    """Tests replace this with a client over a fake upstream."""
    return guarded_async_client(timeout=httpx.Timeout(120.0, connect=10.0))


def chat_jsonl(rows: list[dict[str, str]], system_prompt: str | None) -> bytes:
    """Training file: one ``{"messages": [...]}`` object per line."""
    lines: list[str] = []
    for r in rows:
        msgs: list[dict[str, str]] = []
        if system_prompt:
            msgs.append({"role": "system", "content": system_prompt})
        msgs.append({"role": "user", "content": r["prompt"]})
        msgs.append({"role": "assistant", "content": r["response"]})
        lines.append(json.dumps({"messages": msgs}, ensure_ascii=False))
    return ("\n".join(lines) + "\n").encode("utf-8")


def _headers(p: ProviderRT) -> dict[str, str]:
    h = {"accept": "application/json", "user-agent": "mymlflow-finetune"}
    if p.api_key:
        h["authorization"] = f"Bearer {p.api_key}"
    return h


def _fail(code: int | None, why: str) -> ApiError:
    return ApiError(status.HTTP_502_BAD_GATEWAY, "finetune_provider_error",
                    "the provider refused or could not complete the request",
                    reason=why, provider_status=code or 0)


async def _call(client: httpx.AsyncClient, method: str, url: str, p: ProviderRT, **kw: Any) -> dict[str, Any]:
    try:
        resp = await client.request(method, url, headers=_headers(p), **kw)
    except Exception as exc:  # noqa: BLE001 - transport, DNS, egress guard
        raise _fail(None, type(exc).__name__[:40]) from None
    if resp.status_code >= 300:
        raise _fail(resp.status_code, "http")
    try:
        data = json.loads(resp.content[:MAX_REPLY])
    except ValueError:
        raise _fail(resp.status_code, "bad_json") from None
    return data if isinstance(data, dict) else {}


def _url(p: ProviderRT, path: str) -> str:
    return f"{p.base_url.rstrip('/')}/{path}"


async def _start(p: ProviderRT, model: str, train: bytes, valid: bytes | None, hyper: dict[str, Any],
                 suffix: str | None) -> str:
    client = make_client()
    try:
        async def upload(name: str, blob: bytes) -> str:
            data = await _call(client, "POST", _url(p, "files"), p, data={"purpose": "fine-tune"},
                               files={"file": (name, blob, "application/jsonl")})
            fid = data.get("id")
            if not isinstance(fid, str) or not fid:
                raise _fail(None, "no_file_id")
            return fid

        body: dict[str, Any] = {"model": model, "training_file": await upload("train.jsonl", train),
                                "hyperparameters": hyper}
        if valid:
            body["validation_file"] = await upload("valid.jsonl", valid)
        if suffix:
            body["suffix"] = suffix
        data = await _call(client, "POST", _url(p, "fine_tuning/jobs"), p, json=body)
        jid = data.get("id")
        if not isinstance(jid, str) or not jid:
            raise _fail(None, "no_job_id")
        return jid
    finally:
        await client.aclose()


def start(p: ProviderRT, model: str, train: bytes, valid: bytes | None, hyper: dict[str, Any],
          suffix: str | None) -> str:
    """Upload the data and create the provider job; returns the provider job id."""
    return asyncio.run(_start(p, model, train, valid, hyper, suffix))


async def _poll(p: ProviderRT, job_id: str) -> dict[str, Any]:
    client = make_client()
    try:
        return await _call(client, "GET", _url(p, f"fine_tuning/jobs/{job_id}"), p)
    finally:
        await client.aclose()


def poll(p: ProviderRT, job_id: str) -> dict[str, Any]:
    """``{"status", "model", "error", "trained_tokens"}`` with our status words."""
    raw = asyncio.run(_poll(p, job_id))
    st = str(raw.get("status") or "")
    mapped = {"succeeded": "succeeded", "failed": "failed", "cancelled": "cancelled",
              "running": "running"}.get(st, "queued")
    err = raw.get("error")
    return {"status": mapped, "provider_status": st[:40], "model": raw.get("fine_tuned_model"),
            "error": bool(err), "trained_tokens": raw.get("trained_tokens")}


async def _cancel(p: ProviderRT, job_id: str) -> None:
    client = make_client()
    try:
        await _call(client, "POST", _url(p, f"fine_tuning/jobs/{job_id}/cancel"), p)
    finally:
        await client.aclose()


def cancel(p: ProviderRT, job_id: str) -> None:
    asyncio.run(_cancel(p, job_id))
