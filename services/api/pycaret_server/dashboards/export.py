"""PNG and PDF export of a rendered dashboard, drawn by a bounded child process.

The API process computes the panels (already bounded by the render slot and deadline), then hands the
payload to ``python -m pycaret_server.dashboards.rasterize``. The child has a wall-clock limit, an address
space limit (set by the child itself, where the OS supports it) and runs one at a time per ``dashboard_export_concurrency``, so a
big dashboard cannot starve the API. A failure is a coded error, never a stack trace.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from typing import Any

from fastapi import status

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError

FORMATS = {"png": "image/png", "pdf": "application/pdf"}
_LOCK = threading.Lock()
_SEMS: dict[int, threading.BoundedSemaphore] = {}


def draw(payload: dict[str, Any], fmt: str) -> bytes:
    """The file bytes; :class:`ApiError` ``dashboard_export_busy`` / ``dashboard_export_failed``."""
    s = get_settings()
    with _LOCK:
        sem = _SEMS.setdefault(s.dashboard_export_concurrency, threading.BoundedSemaphore(s.dashboard_export_concurrency))
    if not sem.acquire(timeout=5):
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "dashboard_export_busy",
            "other exports are running; try again in a few seconds",
            headers={"Retry-After": "10"},
        )
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv, payload on stdin
            [sys.executable, "-I", "-m", "pycaret_server.dashboards.rasterize", fmt],
            input=json.dumps(payload, default=str).encode("utf-8"),
            capture_output=True,
            timeout=s.dashboard_export_seconds,
            env={**os.environ, "PYCARET_EXPORT_MEMORY_MB": str(s.dashboard_export_memory_mb)},
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "dashboard_export_failed",
            "the export took too long; remove some panels and try again",
        ) from exc
    finally:
        sem.release()
    if proc.returncode != 0 or not proc.stdout:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "dashboard_export_failed",
            "the export could not be drawn; try fewer panels",
        )
    return proc.stdout
