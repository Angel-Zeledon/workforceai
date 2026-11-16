"""Redact credentials from connector configs before they leave the server.

Credentials belong in a linked ``Secret`` and are never echoed, but a
connector ``config`` is free-form JSON: an HTTP source carries static
``headers`` (often ``X-Api-Key``), query ``params`` can hold an
``api_key``, older SQL connections stored a ``password`` inline, and a
``url`` or DSN can embed ``user:password@`` or a ``?token=`` query
parameter. Every API serialiser of a Connection or DataSource config runs
through :func:`redact_config` (security audit DC-6). The stored row is
untouched, so the drivers keep working; only the response is masked. Key
names stay visible so the UI can still say which header is set.

:func:`redact_url` and :func:`redact_urls_in_text` mask URL credentials
on their own; the audit log and the driver-error log lines use them too
(follow-up sdc2).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import unquote

REDACTED = "********"

_SENSITIVE_KEY = re.compile(
    r"pass(?:word|wd)?|secret|token|api[_-]?key|private[_-]?key|credential|access[_-]?key|"
    r"client[_-]?secret|signature|cookie|authorization",
    re.IGNORECASE,
)
# Values of every entry in these mappings are masked whatever the key is
# called: a request header is as good as a password more often than not.
_ALWAYS_MASKED_MAPPINGS = frozenset({"headers"})

# A query or fragment parameter whose value is a credential: anything the
# key pattern matches, plus the short names signed URLs and APIs use.
_SENSITIVE_PARAM_NAMES = frozenset(
    {"key", "apikey", "sig", "sign", "code", "pass", "pwd", "auth", "jwt", "session", "sid"}
)
# ``scheme://`` then a run of URL characters (stops at whitespace and quotes).
_URL_IN_TEXT = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://[^\s'\"<>`]+")
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://")


def _mask(value: Any) -> Any:
    return REDACTED if value not in (None, "") else value


def _sensitive_param(name: str) -> bool:
    n = unquote(name).strip().lower()
    return n in _SENSITIVE_PARAM_NAMES or bool(_SENSITIVE_KEY.search(n))


def _redact_params(query: str) -> str:
    """Mask credential values in an ``a=1&b=2`` string, keeping its spelling."""
    out = []
    for piece in query.split("&"):
        name, sep, value = piece.partition("=")
        out.append(f"{name}={REDACTED}" if sep and value and _sensitive_param(name) else piece)
    return "&".join(out)


def redact_url(value: str) -> str:
    """Mask the credentials a URL carries; any other string is returned as is.

    - userinfo: ``user:pass@`` keeps the user, ``token@`` (a bare user,
      often a personal access token) is masked whole;
    - query and fragment parameters named like a credential (``token``,
      ``api_key``, ``key``, ``sig``, ``X-Amz-Signature`` …).
    """
    if not isinstance(value, str) or not _SCHEME.match(value):
        return value
    scheme_end = value.index("://") + 3
    rest = value[scheme_end:]
    # Authority ends at the first of / ? #.
    cut = min((i for i in (rest.find(c) for c in "/?#") if i != -1), default=len(rest))
    authority, tail = rest[:cut], rest[cut:]
    if "@" in authority:
        userinfo, host = authority.rsplit("@", 1)
        user, colon, _pw = userinfo.partition(":")
        authority = f"{user}:{REDACTED}@{host}" if colon else f"{REDACTED}@{host}"
    path, hash_, fragment = tail.partition("#")
    path, qmark, query = path.partition("?")
    if qmark:
        query = _redact_params(query)
    if hash_:
        fragment = _redact_params(fragment)
    return f"{value[:scheme_end]}{authority}{path}{qmark}{query}{hash_}{fragment}"


def redact_urls_in_text(text: str) -> str:
    """Apply :func:`redact_url` to every URL inside free text (errors, logs)."""
    if not isinstance(text, str) or "://" not in text:
        return text
    return _URL_IN_TEXT.sub(lambda m: redact_url(m.group(0)), text)


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_urls_in_text(value)
    if isinstance(value, Mapping):
        return redact_config(value)
    if isinstance(value, list):
        return [_redact_value(v) for v in value]
    return value


def redact_config(config: Mapping[str, Any] | None) -> dict[str, Any]:
    """Copy of ``config`` with credential-bearing values replaced.

    Nested mappings and lists are walked, so ``auth: {password: …}`` and a
    list of endpoints are covered; URL-shaped strings anywhere lose their
    userinfo password and credential query parameters.
    """
    out: dict[str, Any] = {}
    for key, value in dict(config or {}).items():
        k = str(key)
        if k in _ALWAYS_MASKED_MAPPINGS and isinstance(value, Mapping):
            out[key] = {hk: _mask(hv) for hk, hv in value.items()}
        elif _SENSITIVE_KEY.search(k) and not isinstance(value, (bool, int, float)):
            out[key] = _mask(value)
        else:
            out[key] = _redact_value(value)
    return out
