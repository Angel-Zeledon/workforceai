"""Shared wait-deadline scaling for the server test-suite.

End-to-end tests block until a real training run finishes. On a loaded
machine (CI runners, many parallel agents, a laptop on battery) the
hard-coded deadlines are too tight and tests fail spuriously even though
nothing is wrong. Every training/trial wait goes through :func:`scaled` so
one env var stretches them all::

    PYCARET_TEST_TIMEOUT_FACTOR=3 uv run --package pycaret-server pytest services/api/tests

The factor defaults to ``1`` (deadlines unchanged). Non-numeric or
non-positive values fall back to ``1`` rather than silently disabling waits.
"""

from __future__ import annotations

import os

ENV_VAR = "PYCARET_TEST_TIMEOUT_FACTOR"


def timeout_factor() -> float:
    """Return the multiplier from ``PYCARET_TEST_TIMEOUT_FACTOR`` (default 1)."""
    raw = os.environ.get(ENV_VAR, "").strip()
    if not raw:
        return 1.0
    try:
        value = float(raw)
    except ValueError:
        return 1.0
    return value if value > 0 else 1.0


def scaled(seconds: float) -> float:
    """Scale a base wait deadline (in seconds) by the configured factor."""
    return float(seconds) * timeout_factor()


def scaled_s(seconds: float) -> int:
    """Like :func:`scaled` but rounded up to whole seconds, for query strings."""
    value = scaled(seconds)
    return int(value) if value == int(value) else int(value) + 1
