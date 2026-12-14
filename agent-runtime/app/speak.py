"""Text to speech for the voice mode (POST /v1/speak).

The browser's own speechSynthesis stays first on the screen (on the device, nothing leaves it, works offline). This is the
optional platform voice: the text of an answer goes to a speech provider only when the department's provider policy lets
its data reach it (the company's own keys, allowed providers, region, zero retention: the same ``candidates()`` as every
call), and the same personal-data rules of the department apply to the text first. A local server (any OpenAI-compatible
speech endpoint: Kokoro, openedai-speech...) is the ``custom`` provider with its base URL and ``SPEAK_MODEL_CUSTOM``.
Nothing is stored or logged: the audio lives in memory for this request.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import time
from typing import Any, Callable

from .models import Usage
from .providers import (ERR_ZERO_RETENTION, ProviderConfig, ProviderError, ProviderPolicy, candidates, failure_code,
                        is_local_endpoint)

log = logging.getLogger("agent_runtime")

MAX_TEXT_CHARS = 1500  # a spoken summary, not a document
ERR_NO_SPEECH_PROVIDER = "no_speech_provider"
_SPEECH_DEFAULT = {"openai": "openai/tts-1"}
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_VOICES = {"alloy", "echo", "fable", "onyx", "nova", "shimmer"}

# (config, text, lang, voice) -> (audio bytes, mime). Replaceable in tests.
SpeakCall = Callable[[ProviderConfig, str, str, str], "tuple[bytes, str]"]


def speech_model(cfg: ProviderConfig) -> str:
    env = os.getenv(f"SPEAK_MODEL_{cfg.id.upper()}", "").strip()
    return env or _SPEECH_DEFAULT.get(cfg.id, "")


def speech_capable(cfg: ProviderConfig) -> bool:
    return bool(speech_model(cfg))


def speech_candidates(configs: list[ProviderConfig], policy: ProviderPolicy) -> list[ProviderConfig]:
    out = [c for c in candidates(configs, policy) if speech_capable(c)]
    if policy.zero_retention_required:
        # the speech endpoint has no per-request no-store control (the `store: false` flag is for chat): only a provider
        # the company attested under contract, or one that runs inside its own network, may hear text under zero retention
        out = [c for c in out if is_local_endpoint(c) or c.id in policy.zdr_attested]
        if not out:
            err = ProviderError(ERR_ZERO_RETENTION, "No speech provider is covered by zero retention; nothing was sent.")
            err.status_code = 422
            raise err
    if not out:
        err = ProviderError(ERR_NO_SPEECH_PROVIDER, "No allowed model provider can speak; nothing was sent.",
                            configured=[c.id for c in configs])
        err.status_code = 422
        raise err
    return out


def clean_text(s: str) -> str:
    return _CTRL.sub("", str(s or "")).strip()[:MAX_TEXT_CHARS]


def litellm_call(cfg: ProviderConfig, text: str, lang: str, voice: str) -> tuple[bytes, str]:
    import litellm  # noqa: PLC0415

    kw: dict[str, Any] = {"api_key": cfg.api_key, "timeout": 40}
    if cfg.base_url:
        kw["api_base"] = cfg.base_url
    r = litellm.speech(model=speech_model(cfg), input=text, voice=voice if voice in _VOICES else "alloy",
                       response_format="mp3", **kw)
    data = getattr(r, "content", b"") or b""
    return bytes(data), "audio/mpeg"


async def speak(text: str, lang: str, voice: str, configs: list[ProviderConfig], policy: ProviderPolicy,
                cost: Callable[[int, int, str, str], float], call: SpeakCall | None = None) -> tuple[str, str, Usage]:
    """Walks the allowed speech-capable providers in order. Returns (audio_b64, mime, usage)."""
    order = speech_candidates(configs, policy)
    call = call or litellm_call
    last: ProviderError | None = None
    tried: list[str] = []
    for cfg in order:
        t0 = time.monotonic()
        try:
            audio, mime = await asyncio.to_thread(call, cfg, text, lang, voice)
        except Exception as exc:  # noqa: BLE001
            err = ProviderError(failure_code(exc))
            log.warning("speak: provider %s failed code=%s ref=%s", cfg.id, err.code, err.ref)
            tried.append(cfg.id)
            last = err
            continue
        if not audio:
            tried.append(cfg.id)
            last = ProviderError(failure_code(RuntimeError("empty audio")))
            continue
        n_in = max(1, len(text) // 4)
        usage = Usage(model=speech_model(cfg), input_tokens=n_in, output_tokens=0,
                      cost_usd=cost(n_in, 0, speech_model(cfg), cfg.id), duration_ms=int((time.monotonic() - t0) * 1000),
                      provider=cfg.id)
        return base64.b64encode(audio).decode(), mime, usage
    assert last is not None
    last.tried = tried
    raise last
