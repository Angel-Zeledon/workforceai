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


def _mask(value: Any) -> Any:
    return REDACTED if value not in (None, "") else value


def redact_config(config: Mapping[str, Any] | None) -> dict[str, Any]:
    """Copy of ``config`` with credential-bearing values replaced."""
    out: dict[str, Any] = {}
    for key, value in dict(config or {}).items():
        k = str(key)
        if k in _ALWAYS_MASKED_MAPPINGS and isinstance(value, Mapping):
            out[key] = {hk: _mask(hv) for hk, hv in value.items()}
        elif k in _KEYED_MAPPINGS and isinstance(value, Mapping):
            out[key] = {
                pk: (_mask(pv) if _SENSITIVE_KEY.search(str(pk)) else pv)
                for pk, pv in value.items()
            }
        elif _SENSITIVE_KEY.search(k) and not isinstance(value, (bool, int, float)):
            out[key] = _mask(value)
        else:
            out[key] = value
    return out
