"""Validation of the name a user gives a promoted pipeline or registered model."""

from __future__ import annotations

from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

#: Column width of ``pipelines.name`` / ``registered_models.name``.
MAX_MODEL_NAME = 128


def clean_model_name(raw: Any) -> str:
    """Return the trimmed name, or raise a coded 400 (blank / not text / too long)."""
    name = raw.strip() if isinstance(raw, str) else ""
    if not name:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "name_is_required", "name is required")
    if len(name) > MAX_MODEL_NAME:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "model_name_too_long",
            f"name must be at most {MAX_MODEL_NAME} characters",
            max=MAX_MODEL_NAME,
        )
    return name
