"""FastAPI app: contrato Go -> agent-runtime."""
from __future__ import annotations

import asyncio
import hmac
import logging
import re
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .engine import AgentEngine, _truthy, select_engine
from .estimate import EstimateRequest, EstimateResponse
from .models import SplitRequest, SplitResponse
from .split import finalize_split
from .gateway import install_routing
from .model_access import model_name
from .providers import (ERR_BAD_OUTPUT, ERR_INTERNAL, ProviderError, config_from_credential, configured_providers, default_provider, is_local_endpoint, offline_mode, external_endpoints, scrub)
from .replan import ReplanRequest, ReplanResponse
from .devils_advocate import CounterargumentRequest, CounterargumentResponse
from .debate import DebateRequest, DebateResponse
from .pii import PiiMasker, PolicyBlocked
from .redact import redact_any, redact_secrets
from .security import build_trace
from .cost_control import CallBudgetError
from .commands import context_sizes, marker_lang
from .models import (
    ChatReplyRequest,
    ChatReplyResponse,
    ConsultRequest,
    ConsultResponse,
    HealthResponse,
    ProviderTestRequest,
    ProviderTestResponse,
    PlanPhaseRequest,
    PlanPhaseResponse,
    PlanPhasesRequest,
    PlanPhasesResponse,
    PlanRequest,
    PlanResponse,
    ReviewRequest,
    ReviewResponse,
    RouteRequest,
    RouteResponse,
    RunTaskRequest,
    RunTaskResponse,
    RunTrace,
    OCRRequest,
    OCRResponse,
    ExtractRequest,
    ExtractResponse,
    AssistPlanRequest,
    AssistPlanResponse,
    SpeakRequest,
    SpeakResponse,
    TranscribeRequest,
    TranscribeResponse,
    SummarizeRequest,
    SummarizeResponse,
    ContextSizesResponse,
    SynthesizeRequest,
    SynthesizeResponse,
)

log = logging.getLogger("agent_runtime")
_TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$")


def simulation_forced() -> bool:
    return _truthy(os.getenv("SIMULATION"))


def scrub_run_task(resp: RunTaskResponse) -> RunTaskResponse:
    """Nada con forma de credencial sale del runtime: ni en el resultado ni en los args
    de un tool_request (el modelo podria repetir un secreto visto en un correo)."""
    data = resp.model_dump()
    for key in ("output", "consults", "tool_requests", "help_request"):
        if data.get(key) is not None:
            data[key] = redact_any(data[key])
    return RunTaskResponse(**data)


def pii_begin(req):
    """Personal identifiers (RFC, CURP, IBAN, CLABE...) never reach the model: they become [CURP-1]-style markers for
    THIS request only. The mode comes from the department's house rules (server decides); default: mask."""
    mode = getattr(getattr(req, "house_rules", None), "pii_mode", "") or getattr(req, "pii_mode", "")
    m = PiiMasker(mode, getattr(req, "dlp_rules", None))  # the department's own data-protection rules ride along
    if not m.active:
        return req, m
    try:
        data = m.mask_any(req.model_dump())
    except PolicyBlocked as exc:  # a rule of the department forbids this data from reaching the model: nothing is sent
        raise HTTPException(status_code=422, detail={
            "code": "data_policy_blocked", "kinds": exc.kinds, "retryable": False,
            "message": "Una regla de protección de datos de tu departamento impide enviar al modelo: "
                       + ", ".join(exc.kinds) + ". Quita ese dato de la solicitud o pide a tu responsable que ajuste la regla."}) from exc
    if m.stats() and "house_rules" in type(req).model_fields:  # tell the model what the markers are
        data["house_rules"] = {**(data.get("house_rules") or {}), "pii_note": True}
    return type(req).model_validate(data), m


def pii_end(resp, m: PiiMasker):
    """Give the person back their own values where the mode allows it (never another request's: m is per request)."""
    if not m.restores or not m.stats():
        return resp
    return type(resp).model_validate(m.restore_any(resp.model_dump()))


def _with_marker_lang(req, text: str):
    """[[lang:xx]] (slash commands: the alias the person typed) overrides the organization locale for this call."""
    loc = marker_lang(text)
    if loc and getattr(req, "locale", None) != loc:
        return req.model_copy(update={"locale": loc})
    return req


def create_app(engine: AgentEngine | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if getattr(app.state, "engine", None) is None:
            app.state.engine = select_engine()
        log.info("agent-runtime mode=%s", app.state.engine.mode)
        yield

    app = FastAPI(title="agent-runtime", version="1.0.0", lifespan=lifespan)
    app.state.engine = engine

    # Shared secret with the backend: when RUNTIME_TOKEN is set, every call except
    # /healthz must carry "Authorization: Bearer <token>". Read per request so that
    # rotating the variable needs no code change; compared in constant time.
    @app.middleware("http")
    async def require_token(request: Request, call_next):
        token = os.getenv("RUNTIME_TOKEN", "")
        if token and request.url.path != "/healthz":
            got = request.headers.get("authorization", "")
            if not hmac.compare_digest(got.encode(), f"Bearer {token}".encode()):
                err = ProviderError(ERR_INTERNAL)  # our own configuration problem: same shape as every error
                log.error("runtime token missing or invalid ref=%s", err.ref)
                return JSONResponse(status_code=401, content={"detail": err.detail()})
        return await call_next(request)

    # W3C trace context: the backend sends the traceparent of the execution (the same trace id as its audit record). It is logged with
    # the call and echoed back, so the runtime's logs join the company's traces; a malformed value is ignored, never trusted.
    @app.middleware("http")
    async def trace_context(request: Request, call_next):
        m = _TRACEPARENT.match(request.headers.get("traceparent", "").strip().lower())
        response = await call_next(request)
        if m and m.group(1) != "0" * 32 and m.group(2) != "0" * 16:
            log.info("trace=%s span=%s path=%s status=%s", m.group(1), m.group(2), request.url.path, response.status_code)
            response.headers["traceparent"] = m.group(0)
        return response

    # Never echo a request body in a validation error: it may carry an organization's API key.
    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError):
        errs = [{"loc": list(e.get("loc", ())), "msg": str(e.get("msg", "")), "type": e.get("type", "")}
                for e in exc.errors()]
        err = ProviderError(ERR_INTERNAL)  # the backend sent a malformed request: ours to fix, never the customer's
        log.warning("invalid request ref=%s: %s", err.ref, errs)
        return JSONResponse(status_code=422, content={"detail": {**err.detail(), "errors": errs}})

    def eng() -> AgentEngine:
        if app.state.engine is None:  # TestClient sin lifespan
            app.state.engine = select_engine()
        return app.state.engine

    def live_engine():
        if not hasattr(app.state, "byo_engine"):
            try:
                from .crewai_engine import CrewAIEngine

                app.state.byo_engine = CrewAIEngine(providers=[], allow_empty=True)
            except Exception as exc:  # CrewAI missing: keep serving with the current engine
                log.error("bring-your-own-model engine unavailable (%s)", type(exc).__name__)
                app.state.byo_engine = None
        return app.state.byo_engine

    def eng_for(req) -> AgentEngine:
        """The engine for a request. A request carrying the organization's own key needs a live engine even
        when the operator configured no key of their own (SIMULATION=true always wins: no network)."""
        e = eng()
        if getattr(req, "provider_credentials", None) and e.mode != "live" and not simulation_forced():
            live = live_engine()
            if live is not None:
                return live
        return e

    async def guarded(coro):
        try:
            return await coro
        except HTTPException:
            raise
        except CallBudgetError as exc:  # the pre-call guard: nothing was sent to the provider
            log.warning("call budget guard: %s", exc)
            base = ProviderError(ERR_INTERNAL).detail()  # the common keys; the guard's own fields win
            raise HTTPException(status_code=exc.status_code, detail={**base, **exc.detail()}) from exc
        except ProviderError as exc:  # stable, explicit: never a silent fallback
            log.warning("provider error code=%s ref=%s tried=%s", exc.code, exc.ref, exc.tried)
            headers = None
            if exc.retry_after_s is not None:  # provider_rate_limited: standard header too (rounded up, >= 1)
                headers = {"Retry-After": str(max(1, int(-(-exc.retry_after_s // 1))))}
            raise HTTPException(status_code=exc.status_code, detail=exc.detail(), headers=headers) from exc
        except ValueError as exc:  # JSON that does not parse / validate after the retry: the model's output, not a crash
            err = ProviderError(ERR_BAD_OUTPUT)
            log.warning("unusable model output ref=%s: %s: %s", err.ref, type(exc).__name__, scrub(str(exc), [])[:300])
            raise HTTPException(status_code=err.status_code, detail=err.detail()) from exc
        except Exception as exc:  # anything not classified: a generic code and a ref, the text only in the log
            err = ProviderError(ERR_INTERNAL)
            log.exception("engine error ref=%s", err.ref)
            raise HTTPException(status_code=err.status_code, detail=err.detail()) from exc

    @app.get("/healthz", response_model=HealthResponse, response_model_exclude_none=True)
    async def healthz():
        reason = getattr(eng(), "fallback_reason", None)
        return HealthResponse(status="degraded" if reason else "ok", mode=eng().mode,  # type: ignore[arg-type]
                              provider=getattr(eng(), "provider", "simulation"), warning=reason,
                              configured_providers=[c.id for c in configured_providers()],
                              configured_models=[{"provider": c.id, "model": model_name(c), "local": is_local_endpoint(c)}
                                                 for c in configured_providers()],
                              default_provider=default_provider(),
                              offline_mode=offline_mode(), external_endpoints=external_endpoints(),
                              routing=install_routing())

    @app.get("/v1/gateway-stats")
    async def gateway_stats():
        """AI gateway counters (semantic cache hit/miss/store, calls per model tier). Counts only, never content."""
        from .gateway import METRICS
        from .semantic_cache import CACHE

        return {"counters": METRICS.snapshot(), "semantic_cache": CACHE.stats()}

    @app.post("/v1/plan", response_model=PlanResponse, response_model_exclude_none=True)
    async def plan(req: PlanRequest):
        req = _with_marker_lang(req, req.request_text)
        req, pm = pii_begin(req)
        return pii_end(await guarded(eng_for(req).plan(req)), pm)

    @app.post("/v1/plan-phases", response_model=PlanPhasesResponse, response_model_exclude_none=True)
    async def plan_phases(req: PlanPhasesRequest):
        req, pm = pii_begin(req)
        return pii_end(await guarded(eng_for(req).plan_phases(req)), pm)

    @app.post("/v1/plan-phase", response_model=PlanPhaseResponse, response_model_exclude_none=True)
    async def plan_phase(req: PlanPhaseRequest):
        req, pm = pii_begin(req)
        return pii_end(await guarded(eng_for(req).plan_phase(req)), pm)

    @app.post("/v1/split", response_model=SplitResponse, response_model_exclude_none=True)
    async def split_parts(req: SplitRequest):
        req = _with_marker_lang(req, req.text)
        req, pm = pii_begin(req)
        return pii_end(finalize_split(await guarded(eng_for(req).split(req)), req), pm)

    @app.post("/v1/replan", response_model=ReplanResponse, response_model_exclude_none=True)
    async def replan(req: ReplanRequest):
        req, pm = pii_begin(req)
        return pii_end(await guarded(eng_for(req).replan(req)), pm)

    @app.post("/v1/run-task", response_model=RunTaskResponse, response_model_exclude_none=True)
    async def run_task(req: RunTaskRequest):
        req = _with_marker_lang(req, req.context.request_text)
        req, pm = pii_begin(req)
        resp = await guarded(eng_for(req).run_task(req))
        out = pii_end(scrub_run_task(resp), pm)
        if req.want_trace:  # V2 thought audit: the prompt exactly as built (masked, as the model saw it), redacted
            out.trace = RunTrace(**build_trace(req))
        return out

    @app.post("/v1/review", response_model=ReviewResponse, response_model_exclude_none=True)
    async def review(req: ReviewRequest):
        req, pm = pii_begin(req)
        resp = await guarded(eng_for(req).review(req))
        data = redact_any(resp.model_dump(exclude={"usage"}))  # nothing with the shape of a credential leaves the runtime
        return pii_end(ReviewResponse(**data, usage=resp.usage), pm)

    @app.post("/v1/counterargument", response_model=CounterargumentResponse, response_model_exclude_none=True)
    async def counterargument(req: CounterargumentRequest):
        req, pm = pii_begin(req)
        resp = await guarded(eng_for(req).counterargument(req))
        data = redact_any(resp.model_dump(exclude={"usage"}))  # nothing with the shape of a credential leaves the runtime
        return pii_end(CounterargumentResponse(**data, usage=resp.usage), pm)

    @app.post("/v1/debate", response_model=DebateResponse, response_model_exclude_none=True)
    async def debate(req: DebateRequest):
        req, pm = pii_begin(req)
        resp = await guarded(eng_for(req).debate(req))
        data = redact_any(resp.model_dump(exclude={"usage"}))  # nothing with the shape of a credential leaves the runtime
        return pii_end(DebateResponse(**data, usage=resp.usage), pm)

    @app.post("/v1/estimate", response_model=EstimateResponse)
    async def estimate(req: EstimateRequest):
        return await guarded(eng().estimate(req))

    @app.post("/v1/consult", response_model=ConsultResponse, response_model_exclude_none=True)
    async def consult(req: ConsultRequest):
        req, pm = pii_begin(req)
        return pii_end(await guarded(eng_for(req).consult(req)), pm)

    @app.post("/v1/synthesize", response_model=SynthesizeResponse, response_model_exclude_none=True)
    async def synthesize(req: SynthesizeRequest):
        req = _with_marker_lang(req, req.request_text)
        req, pm = pii_begin(req)
        return pii_end(await guarded(eng_for(req).synthesize(req)), pm)

    @app.post("/v1/summarize", response_model=SummarizeResponse, response_model_exclude_none=True)
    async def summarize(req: SummarizeRequest):
        req, pm = pii_begin(req)
        resp = await guarded(eng_for(req).summarize(req))
        return pii_end(resp.model_copy(update={"text": redact_secrets(resp.text)}), pm)

    @app.post("/v1/ocr", response_model=OCRResponse, response_model_exclude_none=True)
    async def ocr(req: OCRRequest):
        # No PII masking: the pages are images and the data policy (allowed providers, regions, zero retention) already
        # decides who may see them; nothing is sent to a provider that cannot read images.
        return await guarded(eng_for(req).ocr(req))

    @app.post("/v1/extract", response_model=ExtractResponse, response_model_exclude_none=True)
    async def extract(req: ExtractRequest):
        req, pm = pii_begin(req)  # identifiers are masked for the model and given back in the values (mode permitting)
        resp = await guarded(eng_for(req).extract(req))
        return pii_end(resp, pm)

    @app.post("/v1/assist-plan", response_model=AssistPlanResponse, response_model_exclude_none=True)
    async def assist_plan(req: AssistPlanRequest):
        req, pm = pii_begin(req)
        return pii_end(await guarded(eng_for(req).assist_plan(req)), pm)

    @app.post("/v1/speak", response_model=SpeakResponse, response_model_exclude_none=True)
    async def speak_endpoint(req: SpeakRequest):
        """Voice mode, text to speech. The text is an answer the person is already allowed to read; it still only goes
        to a provider the department's data policy allows, after the department's personal-data rules. Not stored."""
        from .engine import estimate_cost
        from .pii import PiiMasker, PolicyBlocked
        from .providers import configured_providers, policy_from_request
        from .speak import clean_text, speak, speech_candidates

        configs = [] if simulation_forced() else configured_providers()
        policy = policy_from_request(req, "speak")
        if req.dry_run:
            try:
                speech_candidates(configs, policy)
            except ProviderError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc
            return SpeakResponse(available=True)
        text = clean_text(req.text)
        if not text:
            raise HTTPException(status_code=422, detail={"code": "bad_text", "message": "empty text"})
        m = PiiMasker(getattr(req, "pii_mode", "") or "", req.dlp_rules)
        if m.active:
            try:
                masked = m.mask(text)
            except PolicyBlocked as exc:
                raise HTTPException(status_code=422, detail={
                    "code": "data_policy_blocked", "kinds": exc.kinds, "retryable": False,
                    "message": "Una regla de proteccion de datos de tu departamento impide leer este contenido en voz alta."}) from exc
            if m.mode != "allow":
                text = masked  # identifiers are never spoken by a provider unless the department allows them
        audio_b64, mime, usage = await guarded(speak(text, req.lang, req.voice, configs, policy, estimate_cost))
        return SpeakResponse(audio_b64=audio_b64, mime=mime, usage=usage, provider=usage.provider, model=usage.model)

    @app.post("/v1/transcribe", response_model=TranscribeResponse, response_model_exclude_none=True)
    async def transcribe_endpoint(req: TranscribeRequest):
        """Dictation. The audio is only in this request's memory: not logged, not stored, not cached."""
        from .engine import estimate_cost
        from .pii import PiiMasker, PolicyBlocked
        from .providers import configured_providers, policy_from_request
        from .transcribe import audio_candidates, decode_audio, transcribe

        configs = [] if simulation_forced() else configured_providers()
        policy = policy_from_request(req, "transcribe")
        if req.dry_run:  # may this department use platform transcription at all? (no audio involved)
            try:
                audio_candidates(configs, policy)
            except ProviderError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc
            return TranscribeResponse(available=True)
        try:
            audio = decode_audio(req.audio_b64, req.mime)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={"code": "bad_audio", "message": str(exc)}) from exc
        text, usage = await guarded(transcribe(audio, req.mime, req.lang, configs, policy, estimate_cost))
        del audio
        m = PiiMasker(getattr(req, "pii_mode", "") or "", req.dlp_rules)
        if m.active:
            # the department's rules apply to what comes back too: a blocked kind of data is not handed over; in strict
            # mode personal identifiers come back as markers (the other modes give the person their own words)
            try:
                masked = m.mask(text)
            except PolicyBlocked as exc:
                raise HTTPException(status_code=422, detail={
                    "code": "data_policy_blocked", "kinds": exc.kinds, "retryable": False,
                    "message": "Una regla de protección de datos de tu departamento impide dictar este contenido."}) from exc
            if m.mode == "strict":
                text = masked
        return TranscribeResponse(text=text, usage=usage, provider=usage.provider, model=usage.model)

    @app.post("/v1/context-sizes", response_model=ContextSizesResponse)
    async def context_sizes_endpoint(req: RunTaskRequest):
        return context_sizes(req)  # builders only: no model is ever called

    @app.post("/v1/route", response_model=RouteResponse, response_model_exclude_none=True)
    async def route(req: RouteRequest):
        req, pm = pii_begin(req)
        return pii_end(await guarded(eng_for(req).route(req)), pm)

    @app.post("/v1/chat-reply", response_model=ChatReplyResponse, response_model_exclude_none=True)
    async def chat_reply(req: ChatReplyRequest):
        req, pm = pii_begin(req)
        resp = await guarded(eng_for(req).chat_reply(req))
        return pii_end(resp.model_copy(update={"text": redact_secrets(resp.text)}), pm)

    @app.post("/v1/provider-test", response_model=ProviderTestResponse)
    async def provider_test(req: ProviderTestRequest):
        """Connection test with an organization's key: one tiny real call (a test double in SIMULATION).
        Always answers 200 with a stable code, so the UI can explain what is wrong."""
        cfg = config_from_credential(req.credential)
        if cfg is None:
            return ProviderTestResponse(ok=False, code="invalid_request", provider=req.credential.provider,
                                        message="Unknown provider, missing key or missing base URL.")
        e = eng()
        if e.mode != "live" and not simulation_forced():
            e = live_engine() or e
        out = await asyncio.to_thread(e.test_provider, cfg)
        out["message"] = scrub(str(out.get("message", "")), [cfg])
        return ProviderTestResponse(**out)

    return app


app = create_app()
