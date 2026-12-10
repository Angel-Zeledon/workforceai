"""Live lookup of a Hugging Face Hub model card (license, gated flag) for custom imports."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

HUB_API = "https://huggingface.co/api/models/"
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
_NC = ("-nc", "non-commercial", "noncommercial", "research", "cc-by-nc")
_PERMISSIVE = {"apache-2.0", "mit", "bsd-3-clause", "bsd-2-clause", "isc", "cc-by-4.0", "unlicense", "cc0-1.0"}
MAX_BYTES = 400_000


def valid_hub_id(value: str) -> bool:
    return bool(_ID.match(value or ""))


def classify_license(tag: str | None) -> str:
    """``yes`` | ``conditions`` | ``no`` from a Hub license tag (unknown means conditions)."""
    low = (tag or "").strip().lower()
    if not low:
        return "conditions"
    if any(w in low for w in _NC):
        return "no"
    if low in _PERMISSIVE:
        return "yes"
    return "conditions"


def make_client() -> Any:
    from pycaret_server.llm_endpoints.upstream import guarded_async_client
    import httpx

    return guarded_async_client(timeout=httpx.Timeout(10.0, connect=5.0))


async def _get(hub_id: str) -> tuple[int, dict[str, Any]]:
    client = make_client()
    try:
        resp = await client.get(HUB_API + hub_id, headers={"accept": "application/json", "user-agent": "mymlflow"})
        if resp.status_code != 200:
            return resp.status_code, {}
        raw = resp.content[:MAX_BYTES]
        import json

        data = json.loads(raw)
        return 200, data if isinstance(data, dict) else {}
    finally:
        await client.aclose()


def lookup(hub_id: str) -> dict[str, Any]:
    """Facts about a Hub model: ``license``, ``commercial_use``, ``gated``, ``pipeline_tag``, ``revision``."""
    if not valid_hub_id(hub_id):
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "finetune_hub_id_invalid",
                       "a Hub model id looks like owner/name")
    try:
        code, data = asyncio.run(_get(hub_id))
    except Exception as exc:  # noqa: BLE001 - network, DNS, egress policy, bad JSON
        raise ApiError(status.HTTP_502_BAD_GATEWAY, "finetune_hub_unreachable",
                       "the model hub could not be reached") from exc
    if code == 404:
        raise ApiError(status.HTTP_404_NOT_FOUND, "finetune_hub_model_not_found",
                       "that model was not found on the hub", hub_id=hub_id)
    if code != 200:
        raise ApiError(status.HTTP_502_BAD_GATEWAY, "finetune_hub_unreachable",
                       "the model hub could not be reached")
    card = data.get("cardData") or {}
    tag = card.get("license") if isinstance(card, dict) else None
    if not tag:
        for t in data.get("tags") or []:
            if isinstance(t, str) and t.startswith("license:"):
                tag = t.split(":", 1)[1]
                break
    tag = str(tag)[:64] if tag else None
    return {
        "hub_id": hub_id,
        "license": tag or "unknown",
        "commercial_use": classify_license(tag),
        "gated": bool(data.get("gated")),
        "pipeline_tag": data.get("pipeline_tag"),
        "revision": str(data.get("sha") or "main")[:40],
    }
