"""Prepare data: combine and reshape datasets into a new, derived dataset.

A *recipe* (JSON, versioned) lists steps (join, stack, filter, select, rename,
group by, pivot, unpivot, computed column, sort, remove duplicates, sample) over
one or more existing datasets. ``POST .../data-prep/preview`` shows what every
step does on a sample; ``POST .../data-prep`` builds the real table in the
background and registers it as a data source of kind ``derived`` that
pipelines use like any other dataset. These steps run once, before training;
they are not the training-time steps of a pipeline, so a recipe that uses the
target (or dates after the row) can leak the answer into training. The preview
and the build report such cases as warnings.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from pycaret_server.api.data_sources import MAX_SOURCE_NAME, _check_name_available, _serialise
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.plans import check_dataset_count
from pycaret_server.config import get_settings
from pycaret_server.dataprep import expr, service
from pycaret_server.dataprep import recipe as recipe_mod
from pycaret_server.dataprep.errors import DataPrepError
from pycaret_server.db import DataSource, Workspace, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["data-prep"])


class RecipePreviewRequest(BaseModel):
    recipe: dict[str, Any] = Field(description="The recipe (version 1); see GET /data-prep/schema.")
    stop_after: str | None = Field(
        default=None, max_length=40, description="Run only up to this step id (default: all)."
    )


class CreateDerivedRequest(BaseModel):
    name: str = Field(min_length=1, max_length=MAX_SOURCE_NAME)
    description: str | None = Field(default=None, max_length=2000)
    recipe: dict[str, Any]
    auto_recompute: bool = Field(
        default=False,
        description="Rebuild this dataset when one of its inputs is refreshed.",
    )


class UpdateRecipeRequest(BaseModel):
    recipe: dict[str, Any]
    auto_recompute: bool | None = None


def _workspace(db: Session, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    return ws


def _derived(db: Session, data_source_id: str) -> DataSource:
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    return ds


def _need_derived(ds: DataSource) -> None:
    if ds.kind != "derived":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "dataprep_not_derived",
            "This dataset was not made with Prepare data.",
        )


# ------------------------------------------------------------------ schema


@router.get("/data-prep/schema")
def data_prep_schema(user: CurrentUser) -> dict:  # noqa: ARG001
    """Operations, aggregation functions, formula functions and the limits of a recipe."""
    s = get_settings()
    return {
        "version": recipe_mod.VERSION,
        "ops": list(recipe_mod.OPS),
        "join_how": list(recipe_mod.JOIN_HOW),
        "aggregations": list(recipe_mod.AGG_FNS),
        "filter_operators": list(recipe_mod.FILTER_OPERATORS),
        "as_of_directions": list(recipe_mod.ASOF_DIRECTIONS),
        "functions": {k: {"min_args": v[0], "max_args": v[1]} for k, v in expr.FUNCTIONS.items()},
        "limits": {
            "steps": recipe_mod.MAX_STEPS,
            "inputs": recipe_mod.MAX_INPUTS,
            "formula_length": expr.MAX_LENGTH,
            "exponent": expr.MAX_EXPONENT,
            "input_rows": s.dataprep_max_input_rows,
            "rows": s.dataprep_max_rows,
            "columns": s.dataprep_max_columns,
            "pivot_columns": s.dataprep_max_pivot_columns,
            "seconds": s.dataprep_timeout_seconds,
            "preview_input_rows": s.dataprep_preview_input_rows,
        },
    }


# ----------------------------------------------------------------- preview


@router.post("/workspaces/{workspace_id}/data-prep/preview")
async def preview_recipe(
    workspace_id: str,
    payload: RecipePreviewRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Run a recipe on the first rows of each input and report every step.

    Returns, per step, the rows in and out, the columns, the first rows and the
    warnings (rows multiplied by a join, a duplicate key, possible leakage, ...).
    A step that fails does not make the request fail: its ``error`` is set and
    the later steps are not run. Row counts are those of the sample when
    ``sampled`` is true.
    """
    ws = _workspace(db, workspace_id)
    _require_access(user, db, ws.id)
    from pycaret_server import bi_security

    # A recipe preview returns raw rows of its inputs: closed to viewers under row security.
    try:
        inputs = service.resolve_inputs(db, ws.id, service._checked(payload.recipe))  # noqa: SLF001
    except DataPrepError as exc:
        raise service.to_api_error(exc) from exc
    for ds in inputs.values():
        bi_security.guard_user_raw(db, user, ws.id, ds.id)
    s = get_settings()
    enforce_limit(
        request,
        "dataprep-preview",
        str(user.id),
        s.rate_limit_dataprep_preview_user,
        s.rate_limit_dataprep_preview_window_seconds,
    )
    try:
        return await run_in_threadpool(
            service.preview, db, ws.id, payload.recipe, payload.stop_after
        )
    except DataPrepError as exc:
        raise service.to_api_error(exc) from exc


# ------------------------------------------------------------------ create


@router.post("/workspaces/{workspace_id}/data-prep", status_code=status.HTTP_202_ACCEPTED)
def create_derived(
    workspace_id: str,
    payload: CreateDerivedRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Create a derived dataset from a recipe; it is built in the background.

    Answers 202 with the data source in status ``building``; poll
    ``GET /data-sources/{id}/derivation`` (or the data source) until the status is
    ``ready`` or ``failed``.
    """
    ws = _workspace(db, workspace_id)
    require_workspace_writer(user, db, ws.id)
    s = get_settings()
    enforce_limit(
        request,
        "dataprep-build",
        str(user.id),
        s.rate_limit_dataprep_build_user,
        s.rate_limit_dataprep_build_window_seconds,
    )
    name = _check_name_available(db, ws.id, payload.name.strip())
    check_dataset_count(db, ws.id)
    recipe = service.validated(payload.recipe)
    try:
        sources = service.resolve_inputs(db, ws.id, recipe)
    except DataPrepError as exc:
        raise service.to_api_error(exc) from exc
    service.admit(db, ws.id)
    ds = DataSource(
        workspace_id=ws.id,
        name=name,
        kind="derived",
        description=payload.description,
        config={
            "status": "draft",
            "recipe": recipe,
            "inputs": service.fingerprint(sources),
            "auto_recompute": payload.auto_recompute,
            "source": "dataprep",
        },
        created_by=user.id,
    )
    db.add(ds)
    db.commit()
    db.refresh(ds)
    try:
        service.enqueue_build(db, ds, enforce_cap=True)
    except ApiError:
        db.delete(ds)  # parallel requests beat us to the last slot: leave no stray draft
        db.commit()
        raise
    db.refresh(ds)
    return _serialise(ds)


@router.put("/data-sources/{data_source_id}/recipe", status_code=status.HTTP_202_ACCEPTED)
def update_recipe(
    data_source_id: str,
    payload: UpdateRecipeRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Replace the recipe of a derived dataset and rebuild it.

    The previous table stays readable until the new one is built.
    """
    ds = _derived(db, data_source_id)
    require_workspace_writer(user, db, ds.workspace_id)
    _need_derived(ds)
    s = get_settings()
    enforce_limit(
        request,
        "dataprep-build",
        str(user.id),
        s.rate_limit_dataprep_build_user,
        s.rate_limit_dataprep_build_window_seconds,
    )
    recipe = service.validated(payload.recipe)
    try:
        sources = service.resolve_inputs(db, ds.workspace_id, recipe)
        service.check_no_cycle(db, ds.id, recipe)
    except DataPrepError as exc:
        raise service.to_api_error(exc) from exc
    service.require_not_building(ds)  # before anything is saved: a refused edit changes nothing
    service.admit(db, ds.workspace_id)
    cfg = dict(ds.config or {})
    cfg["recipe"] = recipe
    cfg["inputs"] = service.fingerprint(sources)
    if payload.auto_recompute is not None:
        cfg["auto_recompute"] = payload.auto_recompute
    ds.config = cfg
    db.commit()
    service.enqueue_build(db, ds, enforce_cap=True)
    db.refresh(ds)
    return _serialise(ds)


@router.post("/data-sources/{data_source_id}/recompute", status_code=status.HTTP_202_ACCEPTED)
def recompute(
    data_source_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Rebuild a derived dataset from the current data of its inputs."""
    ds = _derived(db, data_source_id)
    require_workspace_writer(user, db, ds.workspace_id)
    _need_derived(ds)
    s = get_settings()
    enforce_limit(
        request,
        "dataprep-build",
        str(user.id),
        s.rate_limit_dataprep_build_user,
        s.rate_limit_dataprep_build_window_seconds,
    )
    service.admit(db, ds.workspace_id)
    service.enqueue_build(db, ds, enforce_cap=True)
    db.refresh(ds)
    return _serialise(ds)


@router.get("/data-sources/{data_source_id}/derivation")
def get_derivation(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Where a dataset comes from (inputs, recipe, whether it is out of date) and what is built from it."""
    ds = _derived(db, data_source_id)
    _require_access(user, db, ds.workspace_id)
    return service.derivation(db, ds)
