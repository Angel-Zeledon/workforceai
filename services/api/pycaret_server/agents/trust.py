"""The artifact safety policy for models trained by compute agents.

A malicious agent can upload anything where a model should be, and the server
unpickles models in many places (predict, plots, reports, deploy, ensembles).
So the rule is one line: **the server never loads a byte that came from an
agent.** It is enforced three ways:

1. an agent trial never gets a ``stored_path`` (the field every loader follows);
   its pickle lives under :data:`QUARANTINE_PREFIX`, listed in ``agent_artifacts``;
2. routes that would load a model call :func:`require_server_loadable`, which
   answers a coded 409 for ``origin == "agent"`` trials;
3. the loader functions refuse a quarantine location (:func:`refuse_quarantine`),
   so even a forged ``stored_path`` cannot reach one.

What the server does accept from an agent is data: metrics, params, the explain
JSON and event stream (size capped), and an ONNX graph that is only parsed in an
isolated child process (``onnx_check``). ONNX is a graph, not code.
"""

from __future__ import annotations

from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

QUARANTINE_PREFIX = "agent-quarantine"
#: Models trained elsewhere and uploaded (``model_upload``): only the sandbox child opens them.
UPLOAD_QUARANTINE_PREFIX = "byo-quarantine"


def quarantine_key(workspace_id: str, run_id: str, name: str) -> str:
    return f"{QUARANTINE_PREFIX}/{workspace_id}/{run_id}/{name}"


def is_quarantined(uri: str | None) -> bool:
    norm = "/" + str(uri or "").replace("\\", "/").lstrip("/")
    return bool(uri) and any(f"/{p}/" in norm for p in (QUARANTINE_PREFIX, UPLOAD_QUARANTINE_PREFIX))


def _not_loadable() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "agent_model_not_loadable",
        "models trained on your own compute stay there: the server does not load them",
    )


def refuse_quarantine(uri: str | None) -> None:
    """Loader guard: never read an agent upload as a model."""
    if is_quarantined(uri):
        raise _not_loadable()


def require_server_loadable(trial: Any) -> None:
    """Route guard: a model trained by an agent is never loaded by the server."""
    if getattr(trial, "origin", "server") == "agent":
        raise _not_loadable()
