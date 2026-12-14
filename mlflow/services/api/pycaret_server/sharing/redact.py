"""Keep share tokens out of the logs.

A share link's secret is in its URL (``/s/<token>``, ``/api/v1/public/shares/<token>``),
and the server's own access log and error lines print URLs. :func:`redact_path`
rewrites those parts; :class:`TokenRedactFilter` applies it to log records
(installed on the access logger when the app is created).
"""

from __future__ import annotations

import logging
import re
from typing import Any

REDACTED = "<redacted>"
_PATTERN = re.compile(
    r"(/embed/d/|/s/d/|/s/|/f/|/c/|/api/v1/public/dashboards/|/api/v1/public/shares/|/api/v1/public/forms/|/api/v1/public/clients/|/api/v1/public/embed/|/api/v1/public/agents/|/a/(?=age_)|/p/(?=[A-Za-z0-9_-]{32,}))[^/?#\s\"']+"
)


def redact_path(text: str) -> str:
    """``text`` with any share token replaced by ``<redacted>``."""
    return _PATTERN.sub(lambda m: m.group(1) + REDACTED, text)


class TokenRedactFilter(logging.Filter):
    """Rewrite share tokens in a log record's message and arguments."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_path(record.msg)
        args: Any = record.args
        if isinstance(args, tuple):
            record.args = tuple(redact_path(a) if isinstance(a, str) else a for a in args)
        elif isinstance(args, dict):
            record.args = {k: redact_path(v) if isinstance(v, str) else v for k, v in args.items()}
        return True


def install() -> None:
    """Attach the filter to the loggers that print request paths (idempotent)."""
    for name in ("uvicorn.access", "uvicorn.error", "uvicorn", "pycaret_server.errors"):
        lg = logging.getLogger(name)
        if not any(isinstance(f, TokenRedactFilter) for f in lg.filters):
            lg.addFilter(TokenRedactFilter())
