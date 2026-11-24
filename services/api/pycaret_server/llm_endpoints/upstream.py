"""Calls to upstream providers: egress-guarded async HTTP, two protocols, one format.

Every adapter speaks OpenAI chat-completions format to the gateway: an
Anthropic server is translated on the way in and out. Nothing here logs or
stores prompts, completions or keys, and an upstream error body is never
forwarded (only a status class, plus the message of a public hosted provider),
because for a customer-chosen ``base_url`` it could be any internal service's
reply.

* The HTTP client dials only addresses the egress guard approved, pinned at
  connect time (DNS rebinding), never follows redirects and ignores
  environment proxies.
* :class:`UpstreamFailure` names why a call failed; ``retryable`` says whether
  the fallback model may try (a 400 from the provider is the caller's mistake
  and is not retried elsewhere).
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
import uuid
import weakref
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from pycaret_server.config import get_settings
from pycaret_server.llm_endpoints.providers import check_port, is_official, target_url
from pycaret_server.security.egress import EgressBlockedError, check_host

#: Largest tokens count taken from a provider's ``usage`` (a hostile value must not overflow a column).
MAX_TOKENS = 1_000_000_000
ANTHROPIC_VERSION = "2023-06-01"
USER_AGENT = "mlflow-es-llm-gateway/1"


class UpstreamFailure(Exception):
    """A provider call that did not produce an answer.

    ``reason`` is a short stable word (``timeout``, ``connect``, ``dns``,
    ``tls``, ``blocked_address``, ``unauthorized``, ``not_found``,
    ``rate_limited``, ``server_error``, ``redirect``, ``bad_request``,
    ``bad_response``, ``too_large``).
    """

    def __init__(
        self,
        reason: str,
        *,
        status: int | None = None,
        retryable: bool = True,
        message: str | None = None,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status
        self.retryable = retryable
        #: Provider message, only for public hosted providers (never custom URLs).
        self.message = message


@dataclass
class ProviderRT:
    """A provider as the gateway uses it: plain data, key in memory only."""

    id: str
    name: str
    kind: str
    protocol: str
    base_url: str
    api_key: str | None = field(default=None, repr=False)


# ------------------------------------------------------------------ client


_DNS_LIMITERS: weakref.WeakKeyDictionary[Any, Any] = weakref.WeakKeyDictionary()


def _dns_limiter() -> Any:
    """Threads for name lookups: their own pool, not the one every sync route shares."""
    import anyio

    loop = asyncio.get_running_loop()
    lim = _DNS_LIMITERS.get(loop)
    if lim is None:
        lim = anyio.CapacityLimiter(get_settings().llm_ep_dns_threads)
        _DNS_LIMITERS[loop] = lim
    return lim


class DnsBusy(OSError):
    """Every lookup slot is taken (abandoned lookups still hold theirs)."""


_DNS_SLOTS: dict[int, threading.BoundedSemaphore] = {}
_DNS_SLOTS_LOCK = threading.Lock()


def _dns_slots() -> threading.BoundedSemaphore:
    n = get_settings().llm_ep_dns_threads
    with _DNS_SLOTS_LOCK:
        return _DNS_SLOTS.setdefault(n, threading.BoundedSemaphore(n))


def _lookup(host: str, port: int) -> list[str]:
    """``check_host`` holding a slot for as long as the thread lives.

    anyio frees its limiter token when a call is abandoned, but the thread keeps
    running until ``getaddrinfo`` returns; this semaphore is released only then,
    so live lookup threads can never exceed ``llm_ep_dns_threads``.
    """
    slots = _dns_slots()
    if not slots.acquire(blocking=False):
        raise DnsBusy("no free lookup slot")
    try:
        return check_host(host, port)
    finally:
        slots.release()


async def resolve_checked(host: str, port: int) -> list[str]:
    """``check_host`` off the loop: bounded threads, abandoned on cancel, hard timeout."""
    import anyio

    try:
        with anyio.fail_after(get_settings().llm_ep_dns_timeout_seconds):
            return await anyio.to_thread.run_sync(
                _lookup, host, port, limiter=_dns_limiter(), abandon_on_cancel=True
            )
    except TimeoutError:
        raise OSError(f"could not resolve {host!r} in time") from None


def _guarded_async_backend() -> Any:
    import httpcore

    class _AsyncGuardedBackend(httpcore.AnyIOBackend):
        """Checks the destination inside ``connect_tcp`` and dials the checked IP."""

        async def connect_tcp(  # type: ignore[override]
            self,
            host: str,
            port: int,
            timeout: float | None = None,
            local_address: str | None = None,
            socket_options: Any = None,
        ) -> Any:
            check_port(host, port)
            try:
                ips = await resolve_checked(host, port)
            except EgressBlockedError:
                raise
            except DnsBusy as exc:
                raise httpcore.ConnectError("lookup slots busy") from exc
            except OSError as exc:
                raise httpcore.ConnectError(f"could not resolve {host!r}") from exc
            last: Exception | None = None
            for ip in ips:
                try:
                    return await super().connect_tcp(
                        ip,
                        port,
                        timeout=timeout,
                        local_address=local_address,
                        socket_options=socket_options,
                    )
                except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                    last = exc
            assert last is not None
            raise last

        async def connect_unix_socket(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ARG002
            raise EgressBlockedError("Unix sockets are not allowed for this destination.")

    return _AsyncGuardedBackend()


def guarded_async_client(**kwargs: Any) -> httpx.AsyncClient:
    """An ``httpx.AsyncClient`` whose every connection goes through the egress guard."""
    transport = httpx.AsyncHTTPTransport()
    pool = transport._pool
    if not hasattr(pool, "_network_backend"):  # pragma: no cover - httpcore changed
        raise RuntimeError("httpcore no longer exposes _network_backend; update the egress guard")
    pool._network_backend = _guarded_async_backend()
    kwargs["follow_redirects"] = False
    return httpx.AsyncClient(transport=transport, **kwargs)


def make_client() -> httpx.AsyncClient:
    """The client the gateway uses (tests replace this with a fake upstream)."""
    return guarded_async_client(timeout=httpx.Timeout(60.0, connect=10.0))


# ------------------------------------------------------------------ helpers


def _headers(p: ProviderRT, *, stream: bool = False) -> dict[str, str]:
    h = {
        "content-type": "application/json",
        "accept": "text/event-stream" if stream else "application/json",
        "user-agent": USER_AGENT,
    }
    if p.protocol == "anthropic":
        h["anthropic-version"] = ANTHROPIC_VERSION
        if p.api_key:
            h["x-api-key"] = p.api_key
    elif p.api_key:
        h["authorization"] = f"Bearer {p.api_key}"
    return h


def classify_exception(exc: BaseException) -> UpstreamFailure:
    """Map a transport exception to an :class:`UpstreamFailure` (no upstream text)."""
    if isinstance(exc, UpstreamFailure):
        return exc
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        if isinstance(cur, EgressBlockedError):
            return UpstreamFailure("blocked_address")
        if isinstance(cur, DnsBusy):
            return UpstreamFailure("busy", retryable=False)
        seen.add(id(cur))
        cur = cur.__cause__ or cur.__context__
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return UpstreamFailure("timeout")
    if isinstance(exc, httpx.ConnectError):
        text = str(exc).lower()
        if "could not resolve" in text or "name or service" in text or "getaddrinfo" in text:
            return UpstreamFailure("dns")
        if "ssl" in text or "certificate" in text or "tls" in text:
            return UpstreamFailure("tls")
        return UpstreamFailure("connect")
    if isinstance(exc, httpx.TransportError):
        return UpstreamFailure("connect")
    return UpstreamFailure("bad_response")


_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def _status_failure(p: ProviderRT, status: int, body: bytes) -> UpstreamFailure:
    message = None
    # Only the vendor's own API speaks for itself; a custom base_url of the same
    # kind could be any public JSON service (a reflection channel).
    if is_official(p.kind, p.base_url) and 400 <= status < 500:
        try:
            err = json.loads(body[:20_000])
            err = err.get("error", err) if isinstance(err, dict) else {}
            msg = err.get("message") if isinstance(err, dict) else None
            if isinstance(msg, str):
                message = _CONTROL.sub(" ", msg).strip()[:300] or None
        except (ValueError, RecursionError):
            pass
    if status in (401, 403):
        return UpstreamFailure("unauthorized", status=status, message=message)
    if status == 404:
        return UpstreamFailure("not_found", status=status, message=message)
    if status == 429:
        return UpstreamFailure("rate_limited", status=status, message=message)
    if status in (408, 409, 425) or status >= 500:
        return UpstreamFailure("server_error", status=status)
    if 300 <= status < 400:
        return UpstreamFailure("redirect", status=status)
    return UpstreamFailure("bad_request", status=status, retryable=False, message=message)


async def _read_capped(resp: httpx.Response) -> bytes:
    limit = get_settings().llm_ep_max_response_bytes
    chunks: list[bytes] = []
    total = 0
    async for part in resp.aiter_bytes():
        total += len(part)
        if total > limit:
            raise UpstreamFailure("too_large")
        chunks.append(part)
    return b"".join(chunks)


def estimate_tokens(text: str) -> int:
    """A rough token count (about 4 characters per token) when a provider reports none."""
    return max(1, (len(text) + 3) // 4)


def estimate_input_tokens(req: dict[str, Any]) -> int:
    """Estimated prompt tokens of an OpenAI-format request (only used for budgeting)."""
    try:
        text = json.dumps(
            {k: req.get(k) for k in ("messages", "tools", "input") if k in req}, ensure_ascii=False
        )
    except (TypeError, ValueError, RecursionError):
        text = ""
    return estimate_tokens(text)


def safe_int(value: Any) -> int:
    """A token count from provider data: non-numeric -> 0, clamped to ``0..MAX_TOKENS``."""
    if isinstance(value, bool):
        return 0
    try:
        n = int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0
    return max(0, min(n, MAX_TOKENS))


# --------------------------------------------------------- request building


def output_cap(req: dict[str, Any], cap: int) -> int:
    """The output-token limit of a call: the caller's ask, never above the endpoint's cap."""
    asked = req.get("max_completion_tokens", req.get("max_tokens"))
    if isinstance(asked, int) and not isinstance(asked, bool) and asked > 0:
        return min(asked, cap)
    return cap


#: Request fields forwarded to an OpenAI-format provider. Anything else
#: (``service_tier``, ``modalities``, ``audio``, ``logprobs``, ``prediction``,
#: ``web_search_options``, vendor extras) can change the real price versus the
#: estimate, so it is dropped.
CHAT_FIELDS = frozenset(
    {
        "messages", "temperature", "top_p", "stop", "tools", "tool_choice", "parallel_tool_calls",
        "response_format", "seed", "presence_penalty", "frequency_penalty", "logit_bias", "user",
    }
)  # fmt: skip
EMBEDDING_FIELDS = frozenset({"input", "encoding_format", "dimensions", "user"})


def build_openai_body(
    p: ProviderRT, model: str, req: dict[str, Any], cap: int, *, stream: bool
) -> dict[str, Any]:
    body = {k: v for k, v in req.items() if k in CHAT_FIELDS}
    limit = output_cap(req, cap)
    body["max_completion_tokens" if p.kind == "openai" else "max_tokens"] = limit
    body["model"] = model
    if stream:
        body["stream"] = True
        body["stream_options"] = {"include_usage": True}
    return body


def _data_url(url: str) -> tuple[str, str] | None:
    if not url.startswith("data:") or ";base64," not in url:
        return None
    head, data = url[5:].split(";base64,", 1)
    return head or "image/png", data


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(part.get("text", ""))
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return "" if content is None else str(content)


def _user_blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    blocks: list[dict[str, Any]] = []
    for part in content if isinstance(content, list) else []:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "text":
            blocks.append({"type": "text", "text": str(part.get("text", ""))})
        elif part.get("type") == "image_url":
            img = part.get("image_url")
            url = img.get("url", "") if isinstance(img, dict) else ""
            url = url if isinstance(url, str) else ""
            parsed = _data_url(url)
            if parsed:
                blocks.append(
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": parsed[0], "data": parsed[1]},
                    }
                )
            elif url:
                blocks.append({"type": "image", "source": {"type": "url", "url": url}})
    return blocks


def _tool_input(arguments: Any) -> dict[str, Any]:
    if isinstance(arguments, dict):
        return arguments
    try:
        parsed = json.loads(arguments or "{}")
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def to_anthropic_body(model: str, req: dict[str, Any], cap: int, *, stream: bool) -> dict[str, Any]:
    """OpenAI chat-completions request -> Anthropic ``/v1/messages`` body."""
    system: list[str] = []
    messages: list[dict[str, Any]] = []

    def add(role: str, blocks: list[dict[str, Any]]) -> None:
        if not blocks:
            return
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"].extend(blocks)
        else:
            messages.append({"role": role, "content": list(blocks)})

    for m in req.get("messages") or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role in ("system", "developer"):
            system.append(_text_of(m.get("content")))
        elif role == "tool":
            add(
                "user",
                [
                    {
                        "type": "tool_result",
                        "tool_use_id": str(m.get("tool_call_id", "")),
                        "content": _text_of(m.get("content")),
                    }
                ],
            )
        elif role == "assistant":
            blocks = _user_blocks(m.get("content"))
            for call in m.get("tool_calls") if isinstance(m.get("tool_calls"), list) else []:
                if not isinstance(call, dict):
                    continue
                fn = call.get("function") if isinstance(call.get("function"), dict) else {}
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": str(call.get("id", "")),
                        "name": str(fn.get("name", "")),
                        "input": _tool_input(fn.get("arguments")),
                    }
                )
            add("assistant", blocks)
        else:
            add("user", _user_blocks(m.get("content")))

    fmt = req.get("response_format") if isinstance(req.get("response_format"), dict) else {}
    if fmt.get("type") == "json_object":
        system.append("Respond with a single valid JSON object and nothing else.")
    elif fmt.get("type") == "json_schema":
        js = fmt.get("json_schema")
        schema = js.get("schema") if isinstance(js, dict) else None
        system.append(
            "Respond with a single valid JSON value matching this JSON Schema and nothing else: "
            + json.dumps(schema or {}, ensure_ascii=False)
        )

    body: dict[str, Any] = {
        "model": model,
        "max_tokens": output_cap(req, cap),
        "messages": messages,
    }
    if system:
        body["system"] = "\n\n".join(s for s in system if s)
    if isinstance(req.get("temperature"), (int, float)):
        body["temperature"] = max(0.0, min(1.0, float(req["temperature"])))
    if isinstance(req.get("top_p"), (int, float)):
        body["top_p"] = req["top_p"]
    stop = req.get("stop")
    if isinstance(stop, str):
        body["stop_sequences"] = [stop]
    elif isinstance(stop, list):
        body["stop_sequences"] = [str(s) for s in stop][:4]
    tools = []
    for t in req.get("tools") if isinstance(req.get("tools"), list) else []:
        fn = (
            t.get("function") if isinstance(t, dict) and isinstance(t.get("function"), dict) else {}
        )
        if isinstance(fn.get("name"), str) and fn["name"]:
            tools.append(
                {
                    "name": fn["name"],
                    "description": fn.get("description", ""),
                    "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
                }
            )
    choice = req.get("tool_choice")
    if tools and choice != "none":
        body["tools"] = tools
        if choice == "required":
            body["tool_choice"] = {"type": "any"}
        elif (
            isinstance(choice, dict)
            and isinstance(choice.get("function"), dict)
            and isinstance(choice["function"].get("name"), str)
        ):
            body["tool_choice"] = {"type": "tool", "name": choice["function"]["name"]}
        else:
            body["tool_choice"] = {"type": "auto"}
    if stream:
        body["stream"] = True
    return body


_FINISH = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "tool_use": "tool_calls",
}


def _anthropic_usage(u: dict[str, Any] | None) -> dict[str, int]:
    u = u or {}
    u = u if isinstance(u, dict) else {}
    inp = min(
        safe_int(u.get("input_tokens"))
        + safe_int(u.get("cache_read_input_tokens"))
        + safe_int(u.get("cache_creation_input_tokens")),
        MAX_TOKENS,
    )
    out = safe_int(u.get("output_tokens"))
    return {"prompt_tokens": inp, "completion_tokens": out, "total_tokens": inp + out}


def from_anthropic_message(msg: dict[str, Any], alias: str) -> dict[str, Any]:
    """Anthropic message -> OpenAI ``chat.completion``."""
    text: list[str] = []
    calls: list[dict[str, Any]] = []
    for block in msg.get("content") if isinstance(msg.get("content"), list) else []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            text.append(str(block.get("text", "")))
        elif block.get("type") == "tool_use":
            calls.append(
                {
                    "id": block.get("id"),
                    "type": "function",
                    "function": {
                        "name": block.get("name"),
                        "arguments": json.dumps(block.get("input") or {}),
                    },
                }
            )
    message: dict[str, Any] = {"role": "assistant", "content": "".join(text) if text else None}
    if calls:
        message["tool_calls"] = calls
    return {
        "id": f"chatcmpl-{msg.get('id') or uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": alias,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": _FINISH.get(msg.get("stop_reason") or "", "stop"),
            }
        ],
        "usage": _anthropic_usage(msg.get("usage")),
    }


# -------------------------------------------------------------- non-stream


@dataclass
class ChatResult:
    body: dict[str, Any]
    input_tokens: int
    output_tokens: int
    estimated: bool = False


def _parse_json(raw: bytes) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise UpstreamFailure("bad_response") from exc
    if not isinstance(data, dict):
        raise UpstreamFailure("bad_response")
    return data


async def _post(
    client: httpx.AsyncClient, p: ProviderRT, url: str, body: dict[str, Any], timeout: float
) -> bytes:
    """POST ``body`` and return the (capped) response bytes; raises :class:`UpstreamFailure`."""
    try:
        async with asyncio.timeout(timeout):
            request = client.build_request("POST", url, headers=_headers(p), json=body)
            resp = await client.send(request, stream=True)
            try:
                raw = await _read_capped(resp)
            finally:
                await resp.aclose()
    except Exception as exc:  # noqa: BLE001 - mapped, never re-raised raw
        raise classify_exception(exc) from None
    if resp.status_code >= 300:
        raise _status_failure(p, resp.status_code, raw)
    return raw


async def call_chat(
    client: httpx.AsyncClient,
    p: ProviderRT,
    model: str,
    alias: str,
    req: dict[str, Any],
    cap: int,
    *,
    timeout: float,
) -> ChatResult:
    """One non-streaming chat call. Raises :class:`UpstreamFailure`."""
    if p.protocol == "anthropic":
        body = to_anthropic_body(model, req, cap, stream=False)
    else:
        body = build_openai_body(p, model, req, cap, stream=False)
    raw = await _post(
        client, p, target_url(p.protocol, p.base_url, "chat/completions"), body, timeout
    )
    data = _parse_json(raw)
    if p.protocol == "anthropic":
        out = from_anthropic_message(data, alias)
    else:
        out = data
        if not isinstance(out.get("choices"), list):
            raise UpstreamFailure("bad_response")
    out["model"] = alias
    usage = out.get("usage") if isinstance(out.get("usage"), dict) else None
    if usage and ("prompt_tokens" in usage or "completion_tokens" in usage):
        return ChatResult(
            out, safe_int(usage.get("prompt_tokens")), safe_int(usage.get("completion_tokens"))
        )
    text = "".join(
        _text_of((c.get("message") or {}).get("content"))
        for c in out.get("choices") or []
        if isinstance(c, dict) and isinstance(c.get("message") or {}, dict)
    )
    est_in, est_out = estimate_input_tokens(req), estimate_tokens(text)
    out["usage"] = {
        "prompt_tokens": est_in,
        "completion_tokens": est_out,
        "total_tokens": est_in + est_out,
    }
    return ChatResult(out, est_in, est_out, estimated=True)


async def call_embeddings(
    client: httpx.AsyncClient,
    p: ProviderRT,
    model: str,
    alias: str,
    req: dict[str, Any],
    *,
    timeout: float,
) -> ChatResult:
    """One embeddings call (OpenAI-compatible providers only)."""
    body = {k: v for k, v in req.items() if k in EMBEDDING_FIELDS}
    body["model"] = model
    raw = await _post(client, p, target_url(p.protocol, p.base_url, "embeddings"), body, timeout)
    data = _parse_json(raw)
    if not isinstance(data.get("data"), list):
        raise UpstreamFailure("bad_response")
    data["model"] = alias
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    tokens = safe_int(usage.get("prompt_tokens")) or safe_int(usage.get("total_tokens"))
    estimated = tokens == 0
    if estimated:
        tokens = estimate_tokens(json.dumps(req.get("input", ""), ensure_ascii=False))
        data["usage"] = {"prompt_tokens": tokens, "total_tokens": tokens}
    return ChatResult(data, tokens, 0, estimated=estimated)


# ----------------------------------------------------------------- streaming


class _AnthropicStream:
    """Anthropic SSE events -> OpenAI chunks (stateful)."""

    def __init__(self, alias: str) -> None:
        self.id = f"chatcmpl-{uuid.uuid4().hex}"
        self.created = int(time.time())
        self.alias = alias
        self.tool_index: dict[int, int] = {}
        self.usage: dict[str, int] = {}
        self.finish = "stop"

    def _chunk(self, delta: dict[str, Any], finish: str | None = None) -> dict[str, Any]:
        return {
            "id": self.id,
            "object": "chat.completion.chunk",
            "created": self.created,
            "model": self.alias,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }

    def feed(self, ev: dict[str, Any]) -> list[dict[str, Any]]:
        kind = ev.get("type")
        if kind == "message_start":
            msg = ev.get("message")
            self.usage = _anthropic_usage(msg.get("usage") if isinstance(msg, dict) else None)
            return [self._chunk({"role": "assistant", "content": ""})]
        if kind == "content_block_start":
            block = ev.get("content_block")
            block = block if isinstance(block, dict) else {}
            if block.get("type") == "tool_use":
                idx = len(self.tool_index)
                self.tool_index[safe_int(ev.get("index"))] = idx
                call = {
                    "index": idx,
                    "id": block.get("id"),
                    "type": "function",
                    "function": {"name": block.get("name"), "arguments": ""},
                }
                return [self._chunk({"tool_calls": [call]})]
            return []
        if kind == "content_block_delta":
            delta = ev.get("delta") if isinstance(ev.get("delta"), dict) else {}
            if delta.get("type") == "text_delta":
                return [self._chunk({"content": delta.get("text", "")})]
            if delta.get("type") == "input_json_delta":
                idx = self.tool_index.get(safe_int(ev.get("index")), 0)
                part = {"index": idx, "function": {"arguments": delta.get("partial_json", "")}}
                return [self._chunk({"tool_calls": [part]})]
            return []
        if kind == "message_delta":
            stop = (ev.get("delta") if isinstance(ev.get("delta"), dict) else {}).get("stop_reason")
            if stop:
                self.finish = _FINISH.get(stop, "stop")
            if ev.get("usage"):
                out = safe_int(
                    (ev["usage"] if isinstance(ev["usage"], dict) else {}).get("output_tokens")
                )
                self.usage["completion_tokens"] = out
                self.usage["total_tokens"] = self.usage.get("prompt_tokens", 0) + out
            return [self._chunk({}, self.finish)]
        if kind == "message_stop":
            return [
                {
                    "id": self.id,
                    "object": "chat.completion.chunk",
                    "created": self.created,
                    "model": self.alias,
                    "choices": [],
                    "usage": dict(self.usage),
                }
            ]
        if kind == "error":
            etype = str(
                (ev.get("error") if isinstance(ev.get("error"), dict) else {}).get("type", "")
            )
            raise UpstreamFailure("rate_limited" if "rate" in etype else "server_error")
        return []


async def _sse_events(resp: httpx.Response) -> AsyncIterator[str]:
    """``data:`` payloads of an SSE response (comments and other fields dropped)."""
    s = get_settings()
    max_line, max_total = s.llm_ep_max_line_bytes, s.llm_ep_max_stream_bytes
    total = 0
    buf = bytearray()
    async for part in resp.aiter_bytes():
        total += len(part)
        if total > max_total:
            raise UpstreamFailure("too_large")
        buf += part
        while (i := buf.find(b"\n")) >= 0:
            line = bytes(buf[:i]).rstrip(b"\r")
            del buf[: i + 1]
            if len(line) > max_line:
                raise UpstreamFailure("too_large")
            if line.startswith(b"data:"):
                yield line[5:].decode("utf-8", "replace").strip()
        if len(buf) > max_line:
            raise UpstreamFailure("too_large")
    tail = bytes(buf).rstrip(b"\r")
    if tail.startswith(b"data:"):
        yield tail[5:].decode("utf-8", "replace").strip()


async def _openai_chunks(resp: httpx.Response, alias: str) -> AsyncIterator[dict[str, Any]]:
    async for payload in _sse_events(resp):
        if payload == "[DONE]":
            return
        try:
            chunk = json.loads(payload)
        except ValueError:
            continue
        if not isinstance(chunk, dict):
            continue
        if isinstance(chunk.get("error"), dict):
            raise UpstreamFailure("server_error")
        chunk["model"] = alias
        yield chunk


async def _anthropic_chunks(resp: httpx.Response, alias: str) -> AsyncIterator[dict[str, Any]]:
    state = _AnthropicStream(alias)
    async for payload in _sse_events(resp):
        try:
            ev = json.loads(payload)
        except ValueError:
            continue
        if isinstance(ev, dict):
            for chunk in state.feed(ev):
                yield chunk


class OpenStream:
    """A provider stream whose first chunk has arrived (so fallback was still possible)."""

    def __init__(
        self, resp: httpx.Response, agen: AsyncIterator[dict[str, Any]], first: dict[str, Any]
    ) -> None:
        self._resp = resp
        self._agen = agen
        self.first = first

    async def chunks(self) -> AsyncIterator[dict[str, Any]]:
        yield self.first
        async for chunk in self._agen:
            yield chunk

    async def aclose(self) -> None:
        """Drop the upstream connection (the client left, or the stream ended)."""
        try:
            aclose = getattr(self._agen, "aclose", None)
            if aclose is not None:
                await aclose()
        finally:
            await self._resp.aclose()


async def open_stream(
    client: httpx.AsyncClient,
    p: ProviderRT,
    model: str,
    alias: str,
    req: dict[str, Any],
    cap: int,
    *,
    first_byte_timeout: float,
) -> OpenStream:
    """Send the request and wait for the first chunk. Raises :class:`UpstreamFailure`."""
    if p.protocol == "anthropic":
        body = to_anthropic_body(model, req, cap, stream=True)
    else:
        body = build_openai_body(p, model, req, cap, stream=True)
    url = target_url(p.protocol, p.base_url, "chat/completions")
    resp: httpx.Response | None = None
    try:
        async with asyncio.timeout(first_byte_timeout):
            request = client.build_request("POST", url, headers=_headers(p, stream=True), json=body)
            resp = await client.send(request, stream=True)
            if resp.status_code >= 300:
                raise _status_failure(p, resp.status_code, await _read_capped(resp))
            agen = (
                _anthropic_chunks(resp, alias)
                if p.protocol == "anthropic"
                else _openai_chunks(resp, alias)
            )
            try:
                first = await agen.__anext__()
            except StopAsyncIteration:
                raise UpstreamFailure("bad_response") from None
    except BaseException as exc:
        if resp is not None:
            await asyncio.shield(resp.aclose())
        if isinstance(exc, (asyncio.CancelledError, KeyboardInterrupt)):
            raise
        raise classify_exception(exc) from None
    return OpenStream(resp, agen, first)


# --------------------------------------------------------------------- probe


#: Probe reasons that must look the same: "this name does not exist" and "this name
#: is an internal address" would otherwise let a caller map the server's own network.
_UNREACHABLE = frozenset({"dns", "blocked_address"})


def _probe_result(
    ok: bool, reason: str | None, status: int | None, models: list[str], latency: int | None
) -> dict[str, Any]:
    if reason in _UNREACHABLE:
        reason = "unreachable"
    elif reason == "busy":
        reason = "timeout"
    return {"ok": ok, "reason": reason, "status": status, "models": models, "latency_ms": latency}


async def probe(
    client: httpx.AsyncClient, p: ProviderRT, *, timeout: float = 10.0
) -> dict[str, Any]:
    """``GET <base>/models``: does the server answer, and does the key work?"""
    url = target_url(p.protocol, p.base_url, "models")
    started = time.monotonic()
    try:
        async with asyncio.timeout(timeout):
            request = client.build_request("GET", url, headers=_headers(p))
            resp = await client.send(request, stream=True)
            try:
                raw = await _read_capped(resp)
            finally:
                await resp.aclose()
    except Exception as exc:  # noqa: BLE001
        return _probe_result(False, classify_exception(exc).reason, None, [], None)
    latency = int((time.monotonic() - started) * 1000)
    if resp.status_code >= 300:
        f = _status_failure(p, resp.status_code, raw)
        reason = f.reason if f.reason != "bad_request" else "bad_response"
        return _probe_result(False, reason, resp.status_code, [], latency)
    models: list[str] = []
    try:
        data = json.loads(raw)
    except ValueError:
        return _probe_result(False, "bad_response", resp.status_code, [], latency)
    if isinstance(data, dict):
        items = data.get("data") if isinstance(data.get("data"), list) else data.get("models")
        if isinstance(items, list):
            models = [
                str(i.get("id") or i.get("name"))
                for i in items
                if isinstance(i, dict) and (i.get("id") or i.get("name"))
            ][:200]
    return _probe_result(True, None, resp.status_code, models, latency)
