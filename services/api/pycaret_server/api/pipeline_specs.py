"""Pipeline Studio: PipelineSpec CRUD + validate (Sub-project A).

Execution (``/pipeline-specs/{id}/execute``) is added in Task 14 once
the dispatch-path wiring exists — this file only covers the design-time
surface: create, read, version, validate.

Not yet mounted in ``app.py`` (Task 15 wires it into the router list).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pycaret.core.tasks import TaskType
from pycaret.steps.compiler import StepValidationError, simulate_schema
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.model_selection import run_plan_from_selection, validate_model_selection
from pycaret_server.api.runs import _serialise_run
from pycaret_server.api.schemas import (
    PipelineSpecCreate,
    PipelineSpecExecuteRequest,
    PipelineSpecResponse,
    PipelineSpecUpdate,
    PipelineSpecValidateRequest,
    PipelineSpecValidateResponse,
    PipelineSpecValidationError,
    RunCreate,
    RunResponse,
)
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Dataset, Experiment, PipelineSpec, Project, get_db
from pycaret_server.runs.dispatch import dispatch_run

router = APIRouter(tags=["pipeline-specs"])


def _data_source_ids(db: Session, specs: Sequence[PipelineSpec]) -> dict[str, str]:
    """Map ``Dataset.id`` → ``DataSource.id`` for every dataset these specs use.

    ``PipelineSpec.dataset_id`` is a FK to ``datasets``, but the editor needs
    the raw ``DataSource`` to profile columns and to execute. One batched
    lookup keeps the list routes at a single extra query.
    """
    dataset_ids = {s.dataset_id for s in specs if s.dataset_id}
    if not dataset_ids:
        return {}
    rows = db.execute(
        select(Dataset.id, Dataset.data_source_id).where(Dataset.id.in_(dataset_ids))
    ).all()
    return {dataset_id: data_source_id for dataset_id, data_source_id in rows}


def _serialize(spec: PipelineSpec, data_source_id: str | None) -> PipelineSpecResponse:
    return PipelineSpecResponse(
        id=spec.id,
        experiment_id=spec.experiment_id,
        dataset_id=spec.dataset_id,
        data_source_id=data_source_id,
        name=spec.name,
        family_id=spec.family_id,
        version=spec.version,
        steps=list(spec.steps_json or []),
        model_selection=dict(spec.model_selection_json or {}),
        created_at=spec.created_at,
        created_by=spec.created_by,
    )


def _serialize_one(db: Session, spec: PipelineSpec) -> PipelineSpecResponse:
    return _serialize(spec, _data_source_ids(db, [spec]).get(spec.dataset_id or ""))


def _serialize_many(db: Session, specs: Sequence[PipelineSpec]) -> list[PipelineSpecResponse]:
    by_dataset = _data_source_ids(db, specs)
    return [_serialize(s, by_dataset.get(s.dataset_id or "")) for s in specs]


def _project_for(db: Session, project_id: str, user: CurrentUser) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    _require_access(user, db, p.workspace_id)
    return p


@router.post(
    "/projects/{project_id}/pipeline-specs",
    response_model=PipelineSpecResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_pipeline_spec(
    project_id: str,
    payload: PipelineSpecCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineSpecResponse:
    _project_for(db, project_id, user)
    try:
        task = TaskType(payload.task)
    except ValueError as e:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"invalid task {payload.task!r}; must be one of {[t.value for t in TaskType]}",
        ) from e
    if task == TaskType.TIME_SERIES:
        # Post-review fix (Finding 1): TimeSeriesExperiment routes through a
        # structurally different native setup that doesn't accept
        # `custom_preprocessing` at all — supporting it would require much
        # larger engine changes that are out of scope here. Reject at
        # creation time so the user gets a clean error immediately rather
        # than a crash at execute time.
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Pipeline Studio does not yet support custom preprocessing for time_series tasks",
        )

    validate_model_selection(payload.task, payload.model_selection)

    # Reuse the existing Experiment-creation path as the backing container
    # (Run.experiment_id is NOT NULL, so every PipelineSpec needs one).
    experiment = Experiment(
        project_id=project_id,
        name=f"pipeline-studio:{payload.name}",
        task=payload.task,
        target=payload.target_column,
        setup_params={},
        created_by=user.id,
    )
    db.add(experiment)
    db.flush()

    spec = PipelineSpec(
        experiment_id=experiment.id,
        dataset_id=payload.dataset_id,
        name=payload.name,
        family_id=str(uuid.uuid4()),
        version=1,
        steps_json=list(payload.steps),
        model_selection_json=dict(payload.model_selection),
        created_by=user.id,
    )
    db.add(spec)
    db.commit()
    db.refresh(spec)
    return _serialize_one(db, spec)


@router.get("/projects/{project_id}/pipeline-specs", response_model=list[PipelineSpecResponse])
def list_pipeline_specs(
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    dataset_id: str | None = None,
) -> list[PipelineSpecResponse]:
    _project_for(db, project_id, user)
    # Latest version per family: fetch all for this project's experiments,
    # keep the max version seen per family_id.
    exp_ids = list(
        db.scalars(select(Experiment.id).where(Experiment.project_id == project_id)).all()
    )
    if not exp_ids:
        return []
    stmt = select(PipelineSpec).where(PipelineSpec.experiment_id.in_(exp_ids))
    if dataset_id is not None:
        # Finding 3: the design spec says this list must be filterable by
        # dataset_id — PipelineSpec.dataset_id already exists as a column,
        # it just wasn't exposed as a query param.
        stmt = stmt.where(PipelineSpec.dataset_id == dataset_id)
    rows = db.scalars(stmt).all()
    latest: dict[str, PipelineSpec] = {}
    for row in rows:
        current = latest.get(row.family_id)
        if current is None or row.version > current.version:
            latest[row.family_id] = row
    return _serialize_many(db, list(latest.values()))


@router.get("/pipeline-specs/{spec_id}", response_model=PipelineSpecResponse)
def get_pipeline_spec(
    spec_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineSpecResponse:
    spec = db.get(PipelineSpec, spec_id)
    if spec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "pipeline spec not found")
    exp = db.get(Experiment, spec.experiment_id)
    proj = db.get(Project, exp.project_id)
    _require_access(user, db, proj.workspace_id)
    return _serialize_one(db, spec)


@router.get(
    "/pipeline-specs/family/{family_id}/versions",
    response_model=list[PipelineSpecResponse],
)
def list_pipeline_spec_versions(
    family_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[PipelineSpecResponse]:
    rows = db.scalars(
        select(PipelineSpec)
        .where(PipelineSpec.family_id == family_id)
        .order_by(PipelineSpec.version)
    ).all()
    if not rows:
        return []
    exp = db.get(Experiment, rows[0].experiment_id)
    proj = db.get(Project, exp.project_id)
    _require_access(user, db, proj.workspace_id)
    return _serialize_many(db, list(rows))


@router.patch(
    "/pipeline-specs/{spec_id}",
    response_model=PipelineSpecResponse,
    status_code=status.HTTP_201_CREATED,
)
def update_pipeline_spec(
    spec_id: str,
    payload: PipelineSpecUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineSpecResponse:
    """Editing never mutates — it inserts the next version in the family."""
    current = db.get(PipelineSpec, spec_id)
    if current is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "pipeline spec not found")
    exp = db.get(Experiment, current.experiment_id)
    proj = db.get(Project, exp.project_id)
    _require_access(user, db, proj.workspace_id)

    if payload.model_selection is not None:
        validate_model_selection(exp.task, payload.model_selection)

    latest_version = db.scalar(
        select(PipelineSpec.version)
        .where(PipelineSpec.family_id == current.family_id)
        .order_by(PipelineSpec.version.desc())
        .limit(1)
    )

    new_spec = PipelineSpec(
        experiment_id=current.experiment_id,
        dataset_id=current.dataset_id,
        name=payload.name if payload.name is not None else current.name,
        family_id=current.family_id,
        version=(latest_version or current.version) + 1,
        steps_json=payload.steps if payload.steps is not None else list(current.steps_json or []),
        model_selection_json=(
            payload.model_selection
            if payload.model_selection is not None
            else dict(current.model_selection_json or {})
        ),
        created_by=user.id,
    )
    db.add(new_spec)
    db.commit()
    db.refresh(new_spec)
    return _serialize_one(db, new_spec)


@router.post("/pipeline-specs/{spec_id}/validate", response_model=PipelineSpecValidateResponse)
def validate_pipeline_spec(
    spec_id: str,
    payload: PipelineSpecValidateRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineSpecValidateResponse:
    spec = db.get(PipelineSpec, spec_id)
    if spec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "pipeline spec not found")
    exp = db.get(Experiment, spec.experiment_id)
    proj = db.get(Project, exp.project_id)
    _require_access(user, db, proj.workspace_id)

    try:
        remaining = simulate_schema(
            list(spec.steps_json or []),
            list(payload.available_columns.keys()),
            column_dtypes=dict(payload.available_columns),
        )
    except StepValidationError as e:
        return PipelineSpecValidateResponse(
            valid=False,
            errors=[PipelineSpecValidationError(step_id=e.step_id, message=e.message)],
        )
    return PipelineSpecValidateResponse(valid=True, remaining_columns=remaining)


@router.post(
    "/pipeline-specs/{spec_id}/execute",
    response_model=RunResponse,
    status_code=status.HTTP_201_CREATED,
)
def execute_pipeline_spec(
    spec_id: str,
    payload: PipelineSpecExecuteRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> RunResponse:
    """Dispatch a Run from a ``PipelineSpec``'s steps + model selection.

    Reuses the existing Run/Trial dispatch machinery — ``dispatch_run``
    decomposes ``plan="create"``/``"compare"`` into Trial-Jobs exactly as
    it does for classic experiments. The only PipelineSpec-specific bit
    is passing ``pipeline_spec=spec`` through so its ``steps_json`` rides
    on the Run snapshot and every Trial-Job's payload, letting
    ``_build_experiment`` compile it into a ``custom_preprocessing``
    sklearn Pipeline at fit time.
    """
    spec = db.get(PipelineSpec, spec_id)
    if spec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "pipeline spec not found")
    experiment = db.get(Experiment, spec.experiment_id)
    proj = db.get(Project, experiment.project_id)
    _require_access(user, db, proj.workspace_id)
    if experiment.task == TaskType.TIME_SERIES.value:
        # Defensive: creation already rejects time_series specs (Finding 1),
        # but guard execute too in case a spec predates that check.
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Pipeline Studio does not yet support custom preprocessing for time_series tasks",
        )

    model_selection = dict(spec.model_selection_json or {})
    validate_model_selection(experiment.task, model_selection)
    plan, model_id, plan_params = run_plan_from_selection(model_selection)
    run_payload = RunCreate(
        plan=plan,
        model_id=model_id,
        plan_params=plan_params,
        sklearn_dataset=payload.sklearn_dataset,
        data_inline=payload.data_inline,
        data_source_id=payload.data_source_id,
    )
    run = dispatch_run(db, experiment, run_payload, user_id=user.id, pipeline_spec=spec)
    return _serialise_run(run, db)
