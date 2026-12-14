"""`LLMRouter` — single entry point every consultation goes through.

Responsibilities:
  1. Load the active `LLMProviderSetting` row for a workspace.
  2. Build a provider instance via `get_provider(...)`.
  3. Call `provider.complete(...)` with the consultation's system/user/schema.
  4. Normalise the response into `LLMAdvice`.
  5. Persist an `LLMConsultation` audit row (even on failure, so errors are
     discoverable in the UI).
  6. Return `(advice, consultation_row_id)`.

Why a router class rather than a bare function: the router is the right
place to own cross-cutting concerns (rate limits, caching, cost accounting,
usage quotas per workspace) when they arrive. Today it's thin.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.crypto import decrypt as _decrypt_secret
from pycaret_server.db import LLMConsultation, LLMProviderSetting
from pycaret_server.llm.language import language_directive
from pycaret_server.llm.providers import LLMProvider, get_provider
from pycaret_server.llm.schemas import LLMAdvice

_log = logging.getLogger(__name__)


@dataclass
class ConsultationContext:
    """Everything a router call needs, shaped for reuse across consultation types."""

    workspace_id: str
    user_id: str
    consultation_type: str
    system: str
    user: str
    output_schema: dict
    # Optional FKs — these correlate the consultation to the domain object.
    project_id: str | None = None
    experiment_id: str | None = None
    run_id: str | None = None
    # Optional hook applied to the normalised advice *before* it is persisted
    # (e.g. strict validation of ``suggested_config_json`` against a catalogue).
    # An exception inside it is recorded as a malformed response.
    postprocess: Callable[[LLMAdvice], LLMAdvice] | None = None
    # UI language of the caller (``en`` / ``es``); appended to the system prompt.
    language: str | None = None
    # Output-token cap handed to the provider; ``None`` keeps the provider default.
    max_tokens: int | None = None
    # What to keep in the audit row instead of ``user`` (e.g. the prompt without
    # example rows, which must never be stored). ``None`` stores ``user``.
    stored_prompt: str | None = None
    # Features whose prompts carry the user's data ("ask your data"): the audit row
    # keeps who asked, when, the provider and the latency, but not the prompt or the
    # answer, and provider errors are logged by type only.
    redact: bool = False


def _egress_error(exc: BaseException) -> BaseException | None:
    from pycaret_server.security.egress import EgressBlockedError

    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        if isinstance(cur, EgressBlockedError):
            return cur
        seen.add(id(cur))
        cur = cur.__cause__ or cur.__context__
    return None


def safe_provider_error(exc: BaseException) -> str:
    """A client-safe description of a provider failure (LL-2).

    SDK exceptions carry the upstream response body, which for a custom
    ``base_url`` may be any internal service's reply. Clients (and the
    stored consultation row) get the status class only; the full exception
    goes to the server log.
    """
    blocked = _egress_error(exc)
    if blocked is not None:
        return str(blocked)
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int):
        if status_code in (401, 403):
            return f"The LLM provider rejected the API key (HTTP {status_code})."
        if status_code == 404:
            return "The LLM provider did not find the model or endpoint (HTTP 404)."
        if status_code == 429:
            return "The LLM provider is rate limiting this key (HTTP 429). Try again later."
        return f"The LLM provider returned an error (HTTP {status_code})."
    name = type(exc).__name__
    if "Timeout" in name:
        return "The LLM provider did not respond in time."
    if "Connect" in name or "Connection" in name:
        return "Could not reach the LLM provider. Check the base URL."
    return f"The LLM call failed ({name}). See the server log for details."


#: Providers that may run without an API key (a local or self-hosted endpoint).
KEYLESS_PROVIDERS = frozenset({"ollama", "custom_openai_compatible"})


def setting_usable(setting: LLMProviderSetting | None) -> bool:
    """Whether the setting can serve a call: enabled, and a key unless the provider is local."""
    if setting is None or not setting.enabled:
        return False
    return bool(setting.api_key_encrypted) or setting.provider in KEYLESS_PROVIDERS


class NoLLMConfigured(RuntimeError):
    """Raised when a workspace has no enabled LLM provider."""


class ConsultationFailed(RuntimeError):
    """A consultation failed after its audit row was persisted (``row``)."""

    def __init__(self, message: str, row: LLMConsultation) -> None:
        super().__init__(message)
        self.row = row


class LLMRouter:
    """One instance per process. Dispatches every consultation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- config

    def get_active_setting(self, session: Session, workspace_id: str) -> LLMProviderSetting | None:
        """Return the first enabled provider setting for the workspace.

        v1 semantics: workspaces have AT MOST one enabled provider at a time.
        Multi-provider routing (cost-aware, capability-aware) is a V2 concern.
        """
        return session.scalar(
            select(LLMProviderSetting).where(
                LLMProviderSetting.workspace_id == workspace_id,
                LLMProviderSetting.enabled.is_(True),
            )
        )

    def get_configured_setting(
        self, session: Session, workspace_id: str
    ) -> LLMProviderSetting | None:
        """The row the settings screen shows: the enabled one, else the latest saved.

        Unlike :meth:`get_active_setting` this also returns a row saved with
        ``enabled=False`` (the key stays on file), so the UI can show it as
        disabled instead of claiming nothing is configured. Callers that need
        a *usable* provider must still check ``enabled`` and ``has_api_key``.
        """
        active = self.get_active_setting(session, workspace_id)
        if active is not None:
            return active
        return session.scalar(
            select(LLMProviderSetting)
            .where(LLMProviderSetting.workspace_id == workspace_id)
            .order_by(LLMProviderSetting.updated_at.desc(), LLMProviderSetting.created_at.desc())
            .limit(1)
        )

    def build_provider(self, setting: LLMProviderSetting) -> LLMProvider:
        if setting.api_key_encrypted:
            api_key = _decrypt_secret(setting.api_key_encrypted)
        elif setting.provider in KEYLESS_PROVIDERS:
            api_key = "not-needed"  # the SDK wants a non-empty string; local servers ignore it
        else:
            raise NoLLMConfigured(f"LLM provider {setting.provider!r} has no API key set.")
        return get_provider(
            provider=setting.provider,
            api_key=api_key,
            model_name=setting.model_name,
            base_url=setting.base_url,
        )

    # ---------------------------------------------------------- consultations

    def consult(
        self,
        session: Session,
        ctx: ConsultationContext,
    ) -> tuple[LLMAdvice, LLMConsultation]:
        """Run one consultation end-to-end. Always persists an audit row.

        Raises
        ------
        NoLLMConfigured
            When the workspace has no enabled provider.
        RuntimeError
            When the provider SDK errors. The audit row is written before the
            raise so the UI can surface the failure from `/llm/consultations`.
        """
        setting = self.get_active_setting(session, ctx.workspace_id)
        if setting is None:
            raise NoLLMConfigured(
                "No LLM provider configured + enabled for this workspace. "
                "Configure one under workspace LLM settings."
            )

        provider = self.build_provider(setting)
        started_ns = time.time_ns()
        started_at = time.perf_counter()
        raw: dict[str, Any] | None = None
        error: str | None = None
        try:
            extra = {"max_tokens": ctx.max_tokens} if ctx.max_tokens else {}
            raw = provider.complete(
                system=ctx.system + language_directive(ctx.language),
                user=ctx.user,
                output_schema=ctx.output_schema,
                **extra,
            )
        except Exception as exc:  # noqa: BLE001
            error = safe_provider_error(exc)
            if ctx.redact:
                _log.warning("LLM consultation failed (%s): %s", ctx.consultation_type, type(exc).__name__)
            else:
                _log.exception("LLM consultation failed")
        latency_ms = (time.perf_counter() - started_at) * 1000

        advice: LLMAdvice
        if raw is not None:
            try:
                advice = LLMAdvice.model_validate(raw)
            except Exception as exc:  # noqa: BLE001
                error = error or f"response_validation_error: {exc}"
                advice = LLMAdvice(
                    suggested_config_json=dict(raw) if isinstance(raw, dict) else {},
                    reasoning_summary="(malformed LLM response)",
                    risk_flags=["malformed_response"],
                )
        else:
            advice = LLMAdvice(risk_flags=["provider_error"])

        if raw is not None and ctx.postprocess is not None:
            try:
                advice = ctx.postprocess(advice)
            except Exception as exc:  # noqa: BLE001
                error = error or f"postprocess_error: {exc}"
                advice = LLMAdvice(
                    reasoning_summary="(LLM response could not be validated)",
                    risk_flags=["malformed_response"],
                )

        row = LLMConsultation(
            id=str(uuid.uuid4()),
            workspace_id=ctx.workspace_id,
            project_id=ctx.project_id,
            experiment_id=ctx.experiment_id,
            run_id=ctx.run_id,
            type=ctx.consultation_type,
            provider=setting.provider,
            model_name=setting.model_name,
            prompt="(not stored)"
            if ctx.redact
            else _truncate(ctx.stored_prompt if ctx.stored_prompt is not None else ctx.user, 20_000),
            response_json={} if ctx.redact else advice.model_dump(),
            generated_config_json=None if ctx.redact else (advice.suggested_config_json or None),
            latency_ms=latency_ms,
            error=error,
            created_by=ctx.user_id,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        _trace_consult(ctx, setting, provider, started_ns, error, advice)

        if error:
            # Persist first, then surface to the caller.
            raise ConsultationFailed(error, row)
        return advice, row

    def test_connection(self, setting: LLMProviderSetting) -> tuple[bool, str | None, float | None]:
        """Lightweight round-trip to verify the provider + API key work.

        Returns ``(ok, error_message, latency_ms)``.
        """
        provider = self.build_provider(setting)
        started = time.perf_counter()
        try:
            provider.complete(
                system="You are a health-check probe. Respond with a minimal JSON object.",
                user="ping",
                output_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["ok"],
                    "properties": {"ok": {"type": "boolean"}},
                },
                max_tokens=32,
            )
            latency = (time.perf_counter() - started) * 1000
            return True, None, latency
        except Exception as exc:  # noqa: BLE001
            latency = (time.perf_counter() - started) * 1000
            _log.warning("LLM test connection failed", exc_info=True)
            return False, safe_provider_error(exc), latency


# --------------------------------------------------------------- singleton


_router: LLMRouter | None = None
_lock = threading.Lock()


def get_router() -> LLMRouter:
    global _router
    with _lock:
        if _router is None:
            _router = LLMRouter()
        return _router


def reset_router() -> None:
    """For test fixtures + reload mode."""
    global _router
    with _lock:
        _router = None


def _trace_consult(
    ctx: ConsultationContext,
    setting: LLMProviderSetting,
    provider: LLMProvider,
    started_ns: int,
    error: str | None,
    advice: LLMAdvice,
) -> None:
    """Record the call as a platform trace (genai); never raises."""
    try:
        from pycaret_server.genai.tracer import record_llm_call

        usage = getattr(provider, "last_usage", None)
        tokens = usage if isinstance(usage, tuple) and len(usage) == 2 else None
        record_llm_call(
            ctx.workspace_id,
            name=ctx.consultation_type,
            provider=setting.provider,
            model=setting.model_name,
            started_ns=started_ns,
            ended_ns=time.time_ns(),
            error=error,
            prompt=None
            if ctx.redact
            else _truncate(
                ctx.stored_prompt if ctx.stored_prompt is not None else ctx.user, 20_000
            ),
            answer=None if ctx.redact else advice.model_dump(),
            tokens=tokens,
            redact=ctx.redact,
        )
    except Exception:  # noqa: BLE001 - tracing must never break a consultation
        _log.debug("platform trace failed", exc_info=True)


def _truncate(s: str, n: int) -> str:
    if len(s) <= n:
        return s
    return s[:n] + f"\n… (truncated, original length {len(s)})"
