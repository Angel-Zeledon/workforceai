"""Redact credentials from connector configs before they leave the server.

Credentials belong in a linked ``Secret`` and are never echoed, but a
connector ``config`` is free-form JSON: an HTTP source carries static
``headers`` (often ``X-Api-Key``), query ``params`` can hold an
``api_key``, and older SQL connections stored a ``password`` inline.
Every API serialiser of a Connection or DataSource config runs through
:func:`redact_config` (security audit DC-6). The stored row is untouched,
so the drivers keep working; only the response is masked. Key names stay
visible so the UI can still say which header is set.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from pycaret_server.redaction import mask_url

REDACTED = "********"

_SENSITIVE_KEY = re.compile(
    r"pass(?:word|wd)?|secret|token|api[_-]?key|private[_-]?key|credential|access[_-]?key|"
    r"client[_-]?secret|signature|cookie|authorization",
    re.IGNORECASE,
)
# Values of every entry in these mappings are masked whatever the key is
# called: a request header is as good as a password more often than not.
_ALWAYS_MASKED_MAPPINGS = frozenset({"headers"})
# Mappings whose entries are masked when the entry's key looks sensitive.
_KEYED_MAPPINGS = frozenset({"params", "query_params", "options", "connect_args"})


# Keys whose string value is a URL / DSN that may carry credentials.
_URL_KEYS = frozenset(
    {"url", "uri", "dsn", "connection_string", "connection_url", "database_url", "base_url"}
)
_QUERY_PARAM = re.compile(r"(?P<pre>[?&;])(?P<key>[^=&;#\s]+)=(?P<val>[^&;#\s]*)")


def _mask(value: Any) -> Any:
    return REDACTED if value not in (None, "") else value


def mask_url_value(text: str) -> str:
    """Mask userinfo and credential-like query parameters in a URL string."""
    out = mask_url(text)

    def _q(m: re.Match[str]) -> str:
        if _SENSITIVE_KEY.search(m.group("key")) and m.group("val"):
            return f"{m.group('pre')}{m.group('key')}={REDACTED}"
        return m.group(0)

    return _QUERY_PARAM.sub(_q, out)


def redact_config(
    config: Mapping[str, Any] | None, *, reveal_headers: bool = False
) -> dict[str, Any]:
    """Copy of ``config`` with credential-bearing values replaced.

    ``reveal_headers`` leaves the values of ``headers`` in clear for callers
    who may edit the connector (a round trip through the edit form must not
    overwrite them with the mask). Credentials in ``url``, ``params`` and
    inline ``password``-style keys are masked for everyone.
    """
    out: dict[str, Any] = {}
    for key, value in dict(config or {}).items():
        k = str(key)
        if k in _ALWAYS_MASKED_MAPPINGS and isinstance(value, Mapping):
            out[key] = (
                dict(value) if reveal_headers else {hk: _mask(hv) for hk, hv in value.items()}
            )
        elif k in _KEYED_MAPPINGS and isinstance(value, Mapping):
            out[key] = {
                pk: (_mask(pv) if _SENSITIVE_KEY.search(str(pk)) else pv)
                for pk, pv in value.items()
            }
        elif k.lower() in _URL_KEYS and isinstance(value, str):
            out[key] = mask_url_value(value)
        elif _SENSITIVE_KEY.search(k) and not isinstance(value, (bool, int, float)):
            out[key] = _mask(value)
        elif isinstance(value, Mapping):
            out[key] = redact_config(value, reveal_headers=reveal_headers)
        else:
            out[key] = value
    return out
