"""mymlflow Office SDK for Python. Thin on purpose: standard library only, typed answers, and the helpers an integration
always needs (OAuth with PKCE, webhook signature check)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

__all__ = ["Client", "ApiError", "ChatAnswer", "new_pkce", "authorize_url", "exchange_code", "refresh_token", "verify_webhook"]


class ApiError(Exception):
    """The server answered with an error. `message` is safe to show; `code` is stable."""

    def __init__(self, status: int, code: str, message: str, retry_after: Optional[int] = None):
        super().__init__(message)
        self.status, self.code, self.message, self.retry_after = status, code, message, retry_after


@dataclass
class ChatAnswer:
    status: str
    agent: Optional[str] = None
    answer: Optional[str] = None
    sources: list = field(default_factory=list)
    request_id: Optional[str] = None
    code: Optional[str] = None
    notes: list = field(default_factory=list)


class Client:
    def __init__(self, base_url: str, token: str, on_behalf_of: Optional[str] = None, retries: int = 2,
                 opener: Optional[Callable[..., Any]] = None, sleep: Callable[[float], None] = time.sleep):
        self._base = base_url.rstrip("/") + "/api/public/v1"
        self._token, self._obo, self._retries = token, on_behalf_of, retries
        self._open = opener or urllib.request.urlopen
        self._sleep = sleep

    def _call(self, method: str, path: str, body: Any = None, extra: Optional[dict] = None) -> Any:
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json", **(extra or {})}
        if self._obo:
            headers["X-On-Behalf-Of"] = self._obo
        data = None
        if body is not None:
            data = json.dumps({k: v for k, v in body.items() if v is not None}).encode()
            headers["Content-Type"] = "application/json"
        attempts = 1 + (self._retries if method == "GET" else 0)
        for i in range(attempts):
            req = urllib.request.Request(self._base + path, data=data, method=method, headers=headers)
            try:
                with self._open(req, timeout=60) as res:
                    raw = res.read()
                    return json.loads(raw) if raw else None
            except urllib.error.HTTPError as e:
                raw = e.read()
                try:
                    payload = json.loads(raw) if raw else {}
                except ValueError:
                    payload = {}
                retry = int(e.headers.get("Retry-After") or 0)
                if (e.code == 429 or e.code >= 500) and i + 1 < attempts:
                    self._sleep(min(retry if retry > 0 else 0.2 * 2 ** i, 5))
                    continue
                raise ApiError(e.code, payload.get("code") or payload.get("error") or "error",
                               payload.get("message") or payload.get("error") or f"HTTP {e.code}", retry or None) from None

    def agents(self): return self._call("GET", "/agents")
    def requests(self): return self._call("GET", "/requests")
    def request(self, id: str): return self._call("GET", "/requests/" + urllib.parse.quote(id, safe=""))
    def submit(self, text: str, budget_cap_usd: Optional[float] = None):
        return self._call("POST", "/requests", {"text": text, "budget_cap_usd": budget_cap_usd})

    def chat(self, text: str, office_id: Optional[str] = None, wait_seconds: Optional[int] = None,
             idempotency_key: Optional[str] = None) -> ChatAnswer:
        r = self._call("POST", "/chat", {"text": text, "office_id": office_id, "wait_seconds": wait_seconds},
                       {"Idempotency-Key": idempotency_key} if idempotency_key else None)
        return ChatAnswer(status=r["status"], agent=r.get("agent"), answer=r.get("answer"), sources=r.get("sources") or [],
                          request_id=r.get("request_id"), code=r.get("code"), notes=r.get("notes") or [])

    def trace(self, request_id: str): return self._call("GET", f"/requests/{urllib.parse.quote(request_id, safe='')}/trace")
    def deliverables(self): return self._call("GET", "/deliverables")
    def deliverable(self, id: str): return self._call("GET", "/deliverables/" + urllib.parse.quote(id, safe=""))
    def approvals(self): return self._call("GET", "/approvals")

    def decide(self, approval_id: str, decision: str, email: str, note: Optional[str] = None):
        return self._call("POST", f"/approvals/{urllib.parse.quote(approval_id, safe='')}/decision",
                          {"decision": decision, "email": email, "note": note})

    def usage(self): return self._call("GET", "/usage")


# ---- OAuth 2.0 authorization code + PKCE ----

def new_pkce() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def authorize_url(base_url: str, client_id: str, redirect_uri: str, scopes: list, state: str, challenge: str) -> str:
    q = urllib.parse.urlencode({"client_id": client_id, "redirect_uri": redirect_uri, "scope": " ".join(scopes), "state": state,
                                "code_challenge": challenge, "code_challenge_method": "S256"})
    return f"{base_url.rstrip('/')}/oauth/consent?{q}"


def _token_call(base_url: str, form: dict, opener: Optional[Callable[..., Any]] = None) -> dict:
    req = urllib.request.Request(base_url.rstrip("/") + "/api/public/oauth/token", data=urllib.parse.urlencode(form).encode(),
                                 method="POST", headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=30) as res:
            return json.loads(res.read())
    except urllib.error.HTTPError as e:
        try:
            code = json.loads(e.read()).get("error", "error")
        except ValueError:
            code = "error"
        raise ApiError(e.code, code, "La autorización no es válida. Vuelve a iniciar el proceso.") from None


def exchange_code(base_url: str, client_id: str, code: str, verifier: str, redirect_uri: str, opener=None) -> dict:
    return _token_call(base_url, {"grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                                  "redirect_uri": redirect_uri, "client_id": client_id}, opener)


def refresh_token(base_url: str, client_id: str, refresh: str, opener=None) -> dict:
    return _token_call(base_url, {"grant_type": "refresh_token", "refresh_token": refresh, "client_id": client_id}, opener)


# ---- webhooks ----

def verify_webhook(secret: str, header: str, raw_body: bytes, tolerance_seconds: int = 300, now: Optional[int] = None) -> bool:
    """Verify a delivery. `raw_body` are the bytes received, before JSON parsing. Rejects a bad signature and a timestamp
    outside the tolerance (replay). Remember the X-AIWOS-Delivery id to drop duplicates."""
    t, sigs = "", []
    for part in header.split(","):
        k, _, v = part.strip().partition("=")
        if k == "t":
            t = v
        elif k == "v1" and v:
            sigs.append(v)
    try:
        ts = int(t)
    except ValueError:
        return False
    if not sigs or abs((now if now is not None else int(time.time())) - ts) > tolerance_seconds:
        return False
    want = hmac.new(secret.encode(), t.encode() + b"." + raw_body, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(s, want) for s in sigs)
