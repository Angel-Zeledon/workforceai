"""Engine-introspection proxy routes.

Thin wrappers over ``pycaret.api`` — the React UI / LLM agents hit these to
render forms and dropdowns without shipping a Python runtime to the browser.
"""

from __future__ import annotations

from fastapi import APIRouter, status
from pycaret.api import (
    describe_model,
    describe_setup_params,
    list_metrics,
    list_models,
)
from pycaret.api.catalogue import tuning_space
from pycaret.core.errors import ConfigurationError, UnknownModelError
from pycaret.core.tasks import TaskType

from pycaret_server.api.model_selection import tuning_methods
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.tuning_limits import tuning_limits

router = APIRouter(prefix="/describe", tags=["describe"])


@router.get("/models")
def list_models_route(task: str) -> list[dict]:
    """List all registered models for a task — returns ModelCard.to_dict()."""
    try:
        return [m.to_dict() for m in list_models(task)]
    except ConfigurationError as e:
        raise from_exception(status.HTTP_400_BAD_REQUEST, e, "bad_request") from e


@router.get("/models/{model_id}")
def describe_model_route(task: str, model_id: str) -> dict:
    try:
        card = describe_model(task, model_id).to_dict()
    except UnknownModelError as e:
        raise ApiError(status.HTTP_404_NOT_FOUND, "not_found", str(e)) from e
    except ConfigurationError as e:
        raise from_exception(status.HTTP_400_BAD_REQUEST, e, "bad_request") from e
    # Which search methods this server can run, so the UI only offers those
    # (Bayesian search needs the optional ``tuning`` extra).
    card["tuning_methods"] = tuning_methods()
    # The limits and defaults of the tuning controls (the UI keeps no copy).
    card["tuning_limits"] = tuning_limits()
    # Discrete option counts per searchable parameter: the web multiplies them
    # (minus manual parameters) to preview the grid size the server will check.
    space = tuning_space(TaskType(task), model_id)
    card["tuning_grid"] = {"sizes": space["grid_sizes"] if space else {}}
    # The optimization engine's editable search space (ranges, log scale, choices) for this model.
    from pycaret_server.api.hpo import _default_space_for

    card["hpo_space"] = _default_space_for(task, model_id)
    return card


@router.get("/metrics")
def list_metrics_route(task: str) -> list[dict]:
    try:
        return [m.to_dict() for m in list_metrics(task)]
    except ConfigurationError as e:
        raise from_exception(status.HTTP_400_BAD_REQUEST, e, "bad_request") from e


@router.get("/setup-params")
def describe_setup_params_route(task: str) -> dict:
    """The schema a React form renders from."""
    try:
        return describe_setup_params(task).to_dict()
    except ConfigurationError as e:
        raise from_exception(status.HTTP_400_BAD_REQUEST, e, "bad_request") from e
