"""Redaction helpers for anything persisted or logged outside the secret store.

Security audit AU-1 / AU-10. The audit log used to redact a short list of
exact field names, so workspace secret ``value``s, webhook signing
``secret``s and connection ``headers`` reached ``audit_logs.payload`` in
clear. This module is the one place that decides what counts as secret:

- :func:`is_secret_route` names the routes whose request bodies are never
  persisted at all (only their top-level field names are kept);
- :func:`scrub` redacts secret-looking fields anywhere in a JSON body, by
  exact name *and* by substring, and masks credentials embedded in URLs;
- :func:`mask_url` strips the userinfo part of a URL before it is logged.

Dependency-free on purpose: the AU-1 data migration carries its own frozen
copy of these rules, and nothing here may import the DB layer.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

REDACTED = "***REDACTED***"

# Exact (normalised) field names whose values are always redacted.
SECRET_FIELDS = frozenset(
    {
        "value",
        "secret",
        "headers",
        "auth",
        "dsn",
        "connection_string",
        "confirm_email",
        "plaintext_token",
        "webhook_url",
    }
)

# A normalised field name containing any of these is redacted too, which
# covers ``client_secret``, ``x_api_key``, ``aws_secret_access_key``,
# ``credentials_json``, ``refresh_token``, ``new_password`` and friends.
SECRET_SUBSTRINGS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "private_key",
    "credential",
    "authorization",
    "cookie",
    "service_account",
)

# Request bodies of these routes are never persisted (path without /api/v1).
_SECRET_ROUTES = (
    re.compile(r"^/workspaces/[^/]+/secrets(/|$)"),
    re.compile(r"^/workspaces/[^/]+/webhooks(/|$)"),
    re.compile(r"^/webhooks(/|$)"),
    re.compile(r"^/workspaces/[^/]+/action-destinations(/|$)"),
    re.compile(r"^/action-destinations(/|$)"),
    re.compile(r"^/workspaces/[^/]+/connections(/|$)"),
    re.compile(r"^/workspaces/[^/]+/llm/settings(/|$)"),
    re.compile(r"^/workspaces/[^/]+/llm-providers(/|$)"),
    re.compile(r"^/llm-providers(/|$)"),
    re.compile(r"^/auth/api-keys(/|$)"),
)

# scheme://user:pass@host — the userinfo is masked wherever it appears.
_URL_USERINFO = re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)(?P<userinfo>[^/@\s]+)@")


def _norm(key: str) -> str:
    return key.strip().lower().replace("-", "_")


def is_secret_field(key: str) -> bool:
    """True when a JSON field called ``key`` may carry a credential."""
    k = _norm(key)
    return k in SECRET_FIELDS or any(s in k for s in SECRET_SUBSTRINGS)


def is_secret_route(path: str) -> bool:
    """True for routes whose request bodies must never be persisted."""
    raw = "/" + path.removeprefix("/api/v1").strip("/")
    return any(p.match(raw) for p in _SECRET_ROUTES)


def mask_url(text: str) -> str:
    """Replace ``user:password@`` in every URL inside ``text`` with ``***@``."""
    return _URL_USERINFO.sub(lambda m: f"{m.group('scheme')}***@", text)


def scrub(obj: Any) -> Any:
    """Return a copy of ``obj`` with secret-looking values redacted."""
    if isinstance(obj, dict):
        return {
            k: (REDACTED if isinstance(k, str) and is_secret_field(k) else scrub(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [scrub(item) for item in obj]
    if isinstance(obj, str) and "@" in obj and "://" in obj:
        return mask_url(obj)
    return obj


def route_summary(body: Any) -> dict[str, Any]:
    """What the audit log keeps for a secret-bearing route: field names only."""
    fields = sorted(str(k) for k in body) if isinstance(body, dict) else []
    return {"_redacted": "secret-bearing route", "_fields": fields}


def redact_redis_url(url: str) -> str:
    """``redis://:pw@host:6379/0`` → ``redis://***@host:6379/0`` (AU-10)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return mask_url(url)
    if not parts.netloc or "@" not in parts.netloc:
        return url
    host = parts.netloc.rsplit("@", 1)[1]
    return urlunsplit((parts.scheme, f"***@{host}", parts.path, parts.query, parts.fragment))


# --------------------------------------------------------------- free text
#
# Prompts and answers of the LLM evaluation and monitoring features: text a user
# typed or a model wrote. Anything that looks like a credential or a personal
# identifier is masked before it is stored or sent to a judge model.

_TEXT_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/=-]{8,}"), "Bearer ***"),
    (re.compile(r"\b(?:sk|pk|rk|xox[abprs]|ghp|gho|ghs|glpat)[-_][A-Za-z0-9_-]{12,}"), "***KEY***"),
    (re.compile(r"\bAKIA[0-9A-Z]{12,}\b"), "***KEY***"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"), "***JWT***"),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|secret|password|passwd|token)\b(\s*[:=]\s*)(\"[^\"]{4,}\"|'[^']{4,}'|\S{4,})"
        ),
        r"\1\2***",
    ),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "***@***"),
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "***NUMBER***"),
)


def redact_text(text: str) -> str:
    """Mask credentials, URL userinfo, e-mail addresses and long digit runs in free text."""
    out = mask_url(text)
    for pattern, repl in _TEXT_RULES:
        out = pattern.sub(repl, out)
    return out
