"""Pipeline Studio: PipelineSpec CRUD + validate (Sub-project A).

Execution (``/pipeline-specs/{id}/execute``) is added in Task 14 once
the dispatch-path wiring exists — this file only covers the design-time
surface: create, read, version, validate.

Not yet mounted in ``app.py`` (Task 15 wires it into the router list).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Any

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pycaret.core.tasks import TaskType
from pycaret.steps.compiler import StepDtypeError, StepValidationError, simulate_schema
from pycaret.steps.dtypes import infer_kind, kind_from_schema_column
from pycaret.steps.time_series import split_time_series_steps
from pycaret.steps.validation import check_step_specs
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.cv_settings import check_group_settings, validation_setup_params
from pycaret_server.api.model_selection import (
    forecast_setup_params,
    min_rows_for_forecast,
    run_plan_from_selection,
    validate_model_selection,
    with_new_pipeline_gap_fill,
)
from pycaret_server.api.project_access import (
    ProjectRole,
    require_project_role,
    require_spec_role,
)
from pycaret_server.api.runs import _serialise_run
from pycaret_server.api.schemas import (
    PipelinePreflightRequest,
    PipelinePreflightResponse,
    PipelineSpecCloneRequest,
    PipelineSpecCreate,
    PipelineSpecExecuteRequest,
    PipelineSpecForkOrigin,
    PipelineSpecResponse,
    PipelineSpecRestoreRequest,
    PipelineSpecUpdate,
    PipelineSpecValidateRequest,
    PipelineSpecValidateResponse,
    PipelineSpecValidationError,
    PipelineStepPreviewRequest,
    PipelineStepPreviewResponse,
    PipelineStepPreviewSample,
    RunCreate,
    RunResponse,
)
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Dataset, DataSource, Experiment, PipelineSpec, Project, get_db
from pycaret_server.errors import ApiError, coded_params, from_exception
from pycaret_server.runs.dispatch import dispatch_run
from pycaret_server.runs.run_preflight import Issue, refuse_blocking, run_preflight, suitability
from pycaret_server.runs.step_failures import coded_step_failure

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


def _fork_origins(db: Session, specs: Sequence[PipelineSpec]) -> dict[str, PipelineSpecForkOrigin]:
    """Map ``PipelineSpec.id`` -> where it was forked from, for the specs that have a live source."""
    source_ids = {s.forked_from_spec_id for s in specs if s.forked_from_spec_id}
    if not source_ids:
        return {}
    sources = {
        row.id: row for row in db.scalars(select(PipelineSpec).where(PipelineSpec.id.in_(source_ids)))
    }
    out: dict[str, PipelineSpecForkOrigin] = {}
    for s in specs:
        src = sources.get(s.forked_from_spec_id or "")
        if src is not None:
            out[s.id] = PipelineSpecForkOrigin(
                spec_id=src.id,
                version=s.forked_from_version or src.version,
                name=src.name,
                deleted=src.deleted_at is not None,
            )
    return out


def _serialize(
    spec: PipelineSpec,
    data_source_id: str | None,
    fork: PipelineSpecForkOrigin | None = None,
) -> PipelineSpecResponse:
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
        recipe_variants=list((spec.model_selection_json or {}).get("recipe_variants") or []),
        created_at=spec.created_at,
        created_by=spec.created_by,
        label=spec.label,
        restored_from_version=spec.restored_from_version,
        forked_from=fork,
    )


def _serialize_one(db: Session, spec: PipelineSpec) -> PipelineSpecResponse:
    return _serialize(
        spec,
        _data_source_ids(db, [spec]).get(spec.dataset_id or ""),
        _fork_origins(db, [spec]).get(spec.id),
    )


def _serialize_many(db: Session, specs: Sequence[PipelineSpec]) -> list[PipelineSpecResponse]:
    by_dataset = _data_source_ids(db, specs)
    forks = _fork_origins(db, specs)
    return [_serialize(s, by_dataset.get(s.dataset_id or ""), forks.get(s.id)) for s in specs]


def _project_for(db: Session, project_id: str, user: CurrentUser, min_role: ProjectRole) -> Project:
    return require_project_role(db, user, project_id, min_role)


def _schema_kinds(schema: dict[str, Any] | None) -> dict[str, str]:
    """Column kinds of a stored dataset schema (dtype, else the sampled rows)."""
    schema = schema or {}
    samples = list(schema.get("sample_rows") or [])
    out: dict[str, str] = {}
    for c in schema.get("columns") or []:
        if "name" not in c:
            continue
        kind = kind_from_schema_column(c, samples)
        if kind is not None:
            out[c["name"]] = kind
    return out


def _new_pipeline_validation(
    db: Session,
    selection: dict[str, Any],
    task: str,
    target: str | None,
    dataset_id: str | None,
    workspace_id: str,
) -> dict[str, Any]:
    """A new pipeline on data with dates tests on the most recent rows (audit H1).

    Only when the caller chose no validation: the model is used on the next
    period, so the score should come from the newest rows. Pipelines that
    already exist keep their split (preflight suggests the change instead); the
    random split is one click away.
    """
    if task not in ("classification", "regression") or not target:
        return selection
    if (selection or {}).get("validation") or dataset_id is None:
        return selection
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.workspace_id != workspace_id:
        return selection
    dates = [
        name
        for name, kind in _schema_kinds(dataset.schema_json).items()
        if kind == "datetime" and name != target
    ]
    if not dates:
        return selection
    return {
        **(selection or {}),
        "validation": {"fold_strategy": "time_holdout", "time_column": dates[0]},
    }


PIPELINE_NAME_MAX = 100
"""Longest pipeline name: the backing experiment is ``pipeline-studio:<name> (n)`` in a 128-char column."""


def clean_pipeline_name(raw: str) -> str:
    """Trim a pipeline name; refuse an empty or over-long one with a coded error."""
    name = (raw or "").strip()
    if not name:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "pipeline_name_empty",
            "the pipeline needs a name",
        )
    if len(name) > PIPELINE_NAME_MAX:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "pipeline_name_too_long",
            f"the pipeline name is longer than {PIPELINE_NAME_MAX} characters",
            max=PIPELINE_NAME_MAX,
            length=len(name),
        )
    return name


def _step_error(e: StepValidationError) -> HTTPException:
    code, params = coded_params(e)
    if code is not None:
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, code, f"step {e.step_id}: {e.message}", **params
        )
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_ENTITY,
        "step_step_id_message",
        f"step {e.step_id}: {e.message}",
        step_id=e.step_id,
        message_=e.message,
    )


def check_spec_steps(steps: list[dict[str, Any]]) -> None:
    """422 (coded, per step) when the step list is malformed or a parameter is invalid."""
    try:
        check_step_specs(steps)
    except StepValidationError as e:
        raise _step_error(e) from e


MAX_RECIPE_VARIANTS = 12
_VARIANT_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
VARIANT_NAME_MAX = 64
MAX_VARIANT_STEPS = 40
# Ids that name a recipe mode in a trial key (``lr@auto``): a custom variant
# may not shadow them.
RESERVED_VARIANT_IDS = frozenset({"auto", "base"})


def check_recipe_variants(variants: Any) -> list[dict[str, Any]]:
    """Validate ``recipe_variants`` (422, coded) and return them canonical.

    Each variant is ``{id, name, steps}``; its steps are checked exactly like
    a spec's ``steps`` (structure and parameters), with ``variant_id`` added to
    any step error so the editor can point at the right variant.
    """
    from pycaret.steps.base import canonicalize_steps

    if variants is None:
        return []
    if not isinstance(variants, list):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "recipe_variants_must_be_list",
            "recipe_variants must be a list",
        )
    if len(variants) > MAX_RECIPE_VARIANTS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "recipe_variants_over_limit",
            f"a pipeline can have at most {MAX_RECIPE_VARIANTS} recipe variants",
            max=MAX_RECIPE_VARIANTS,
        )
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, v in enumerate(variants):
        vid = v.get("id") if isinstance(v, dict) else None
        if not isinstance(vid, str) or not _VARIANT_ID.match(vid):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "recipe_variant_id_invalid",
                f"recipe_variants[{i}].id must be 1-40 letters, digits, '-' or '_'",
                i=i,
            )
        if vid.lower() in RESERVED_VARIANT_IDS:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "recipe_variant_id_reserved",
                f"recipe variant id {vid!r} is reserved; pick another id",
                variant_id=vid,
            )
        if vid in seen:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "recipe_variant_id_duplicate",
                f"recipe variant {vid!r} is listed more than once",
                variant_id=vid,
            )
        seen.add(vid)
        name = v.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > VARIANT_NAME_MAX:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "recipe_variant_name_invalid",
                f"recipe variant {vid!r} needs a name of up to {VARIANT_NAME_MAX} characters",
                variant_id=vid,
                max=VARIANT_NAME_MAX,
            )
        if not isinstance(v.get("steps", []), list):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "recipe_variant_steps_invalid",
                f"recipe variant {vid!r}: steps must be a list",
                variant_id=vid,
            )
        if len(v.get("steps") or []) > MAX_VARIANT_STEPS:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "recipe_variant_too_many_steps",
                f"recipe variant {vid!r} can have at most {MAX_VARIANT_STEPS} steps",
                variant_id=vid,
                max=MAX_VARIANT_STEPS,
            )
        steps = canonicalize_steps(v.get("steps") if isinstance(v.get("steps"), list) else [])
        try:
            check_step_specs(steps)
        except StepValidationError as e:
            err = _step_error(e)
            err.params = {**err.params, "variant_id": vid}  # type: ignore[attr-defined]
            raise err from e
        out.append({"id": vid, "name": name.strip(), "steps": steps})
    return out


def with_variants(
    selection: dict[str, Any], variants: list[dict[str, Any]] | None
) -> dict[str, Any]:
    """``selection`` carrying ``variants`` (``None`` leaves it as it is; ``[]`` removes them)."""
    out = dict(selection or {})
    if variants is not None:
        if variants:
            out["recipe_variants"] = variants
        else:
            out.pop("recipe_variants", None)
    return out


def checked_selection(
    selection: dict[str, Any], recipe_variants: list[dict[str, Any]] | None
) -> dict[str, Any]:
    """``selection`` with its (validated) recipe variants; explicit ones win."""
    incoming = (
        recipe_variants if recipe_variants is not None else (selection or {}).get("recipe_variants")
    )
    if incoming is None:
        return dict(selection or {})
    return with_variants(selection, check_recipe_variants(incoming))


def check_steps_on_kinds(
    steps: list[dict[str, Any]],
    columns: list[str],
    kinds: dict[str, str],
    *,
    task: str | None,
    target: str | None,
) -> None:
    """422 when a step is configured on a column kind it cannot process.

    Only the dtype rule is checked here (references are validated elsewhere):
    columns absent from ``columns`` or ``kinds`` are skipped.
    """
    if not steps or not kinds:
        return
    try:
        if task == TaskType.TIME_SERIES.value:
            cols = list(columns)
            if target and target not in cols:
                cols.append(target)
            exogenous, _ = split_time_series_steps(steps, cols, target or "", kinds)
            simulate_schema(exogenous, [c for c in cols if c != target], column_dtypes=kinds)
        else:
            simulate_schema(steps, columns, column_dtypes=kinds)
    except StepDtypeError as e:
        raise _step_error(e) from e
    except StepValidationError:
        return  # other problems are reported by their own checks


def _check_dataset_step_kinds(
    db: Session,
    dataset_id: str | None,
    workspace_id: str,
    steps: list[dict[str, Any]],
    *,
    task: str | None,
    target: str | None,
) -> None:
    dataset = db.get(Dataset, dataset_id) if dataset_id else None
    if dataset is None or dataset.workspace_id != workspace_id:
        return
    schema = dataset.schema_json or {}
    names = [c["name"] for c in schema.get("columns") or [] if "name" in c]
    check_steps_on_kinds(steps, names, _schema_kinds(schema), task=task, target=target)


def check_time_series_steps(
    steps: list[dict[str, Any]],
    target: str | None,
    columns: list[str] | None = None,
    column_dtypes: dict[str, str] | None = None,
    *,
    date_column: str | None = None,
) -> list[str]:
    """Validate a forecasting pipeline's steps (422 on error).

    Each step must act either on the target series alone (invertible
    transforms only) or on exogenous columns only. Without ``columns`` (no
    known dataset schema) column existence is not checked, only those
    rules. An explicit ``date_column`` (the series' time index) may not be the
    target nor be used by a step. Returns the exogenous columns left after
    the steps.
    """
    from pycaret_server.runs.time_series import TimeSeriesDataError, check_steps_avoid_date_column

    if not target:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "a_time_series_pipeline_needs_a_target",
            "a time_series pipeline needs a target column (the series to forecast)",
        )
    if date_column:
        if date_column == target:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "date_column_is_the_series_being_forecast",
                f"{date_column!r} is the series being forecast; it cannot also be the date column",
                date_column=date_column,
            )
        try:
            check_steps_avoid_date_column(steps, date_column)
        except TimeSeriesDataError as e:
            raise from_exception(status.HTTP_422_UNPROCESSABLE_ENTITY, e) from e
    if columns is None:
        referenced = [c for step in steps for c in step.get("columns") or []]
        columns = list(dict.fromkeys([target, *referenced]))
    elif target not in columns:
        columns = [*columns, target]
    try:
        exogenous, _ = split_time_series_steps(steps, columns, target, column_dtypes)
        return simulate_schema(
            exogenous, [c for c in columns if c != target], column_dtypes=column_dtypes
        )
    except StepValidationError as e:
        raise _step_error(e) from e


def _date_column_of(selection: dict[str, Any] | None) -> str | None:
    """The explicit date column of a forecasting selection, if one was chosen."""
    return ((selection or {}).get("forecast") or {}).get("date_column") or None


def _save_date_column(
    db: Session,
    selection: dict[str, Any] | None,
    dataset_id: str | None,
    workspace_id: str,
    target: str | None,
) -> str | None:
    """The date column a forecasting pipeline's steps must avoid, as known at save time.

    The explicit choice when there is one, else the column the worker would
    auto-detect, judged from the linked dataset's stored schema. Without a
    usable dataset only the explicit choice is known; execute re-checks on
    the real data either way.
    """
    explicit = _date_column_of(selection)
    if explicit or dataset_id is None:
        return explicit
    from pycaret_server.runs.time_series import date_column_from_schema

    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.workspace_id != workspace_id:
        return None
    return date_column_from_schema(dataset.schema_json, target)


def _dataset_column_names(
    db: Session, dataset_id: str | None, workspace_id: str
) -> list[str] | None:
    """Column names of a dataset in ``workspace_id`` (``None`` when unknown)."""
    if dataset_id is None:
        return None
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.workspace_id != workspace_id:
        return None
    names = [c["name"] for c in (dataset.schema_json or {}).get("columns") or [] if "name" in c]
    return names or None


def check_validation_columns(
    task: str,
    selection: dict[str, Any] | None,
    *,
    target: str | None,
    steps: list[dict[str, Any]],
    columns: list[str] | None = None,
) -> None:
    """422 when the ``validation`` block's group column is the target, is used by
    a step, or (when ``columns`` is known) is missing from the dataset."""
    block = (selection or {}).get("validation")
    if not block:
        return
    check_group_settings(
        task,
        block,
        where="model_selection.validation",
        target=target,
        columns=columns,
        steps=steps,
    )


def validate_steps_on_dataset(
    db: Session,
    project: Project,
    dataset_id: str,
    steps: list[dict[str, Any]],
    target_column: str | None,
    *,
    check_steps: bool = True,
    task: str | None = None,
) -> None:
    """Re-validate ``steps`` (and the target) against another dataset.

    With ``check_steps=False`` only the dataset and the target are checked.

    Raises ``HTTPException`` 404 if the dataset is not in the project's
    workspace, 422 when a column reference or the target does not exist.
    """
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.workspace_id != project.workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "dataset_not_found", "dataset not found")
    columns = list((dataset.schema_json or {}).get("columns") or [])
    names = [c["name"] for c in columns if "name" in c]
    if not names:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "dataset_has_no_known_schema",
            "dataset has no known schema",
        )
    if target_column and target_column not in names:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "target_column_target_column_does_not_exist",
            f"target column {target_column!r} does not exist in the selected dataset",
            target_column=target_column,
        )
    if not check_steps:
        return
    dtypes = _schema_kinds(dataset.schema_json)
    if task == TaskType.TIME_SERIES.value:
        check_time_series_steps(steps, target_column, names, dtypes)
        return
    try:
        simulate_schema(steps, names, column_dtypes=dtypes)
    except StepValidationError as e:
        raise _step_error(e) from e


def _unique_experiment_name(db: Session, project_id: str, base: str) -> str:
    """``pipeline-studio:<base>`` made unique within the project."""
    taken = set(db.scalars(select(Experiment.name).where(Experiment.project_id == project_id)))
    candidate = f"pipeline-studio:{base}"
    n = 2
    while candidate in taken:
        candidate = f"pipeline-studio:{base} ({n})"
        n += 1
    return candidate


def create_spec_family(
    db: Session,
    user: CurrentUser,
    project: Project,
    *,
    name: str,
    task: str,
    target_column: str | None,
    dataset_id: str | None,
    steps: list[dict[str, Any]],
    model_selection: dict[str, Any],
    validate_columns: bool = True,
    validate_target: bool = True,
    forked_from: PipelineSpec | None = None,
) -> PipelineSpec:
    """Create a new family (v1) with its own backing experiment.

    Shared by clone and create-from-template. Validates the task, the model
    selection against the catalogue for that task and, when a dataset is
    given and ``validate_columns`` is true, the steps' column references
    against its schema.
    """
    name = clean_pipeline_name(name)
    try:
        parsed = TaskType(task)
    except ValueError as e:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "invalid_task_task_must_be_one_of",
            f"invalid task {task!r}; must be one of {[t.value for t in TaskType]}",
            task=task,
            value=[t.value for t in TaskType],
        ) from e
    model_selection = checked_selection(model_selection, None)
    validate_model_selection(task, model_selection)
    if forked_from is None:
        model_selection = with_new_pipeline_gap_fill(task, target_column, model_selection)
    check_validation_columns(
        task,
        model_selection,
        target=target_column if validate_target else None,
        steps=steps if validate_columns else [],
        columns=(
            _dataset_column_names(db, dataset_id, project.workspace_id)
            if validate_columns
            else None
        ),
    )
    if parsed == TaskType.TIME_SERIES:
        check_time_series_steps(
            steps,
            target_column,
            date_column=_save_date_column(
                db, model_selection, dataset_id, project.workspace_id, target_column
            ),
        )
    if dataset_id is not None and (validate_columns or validate_target):
        validate_steps_on_dataset(
            db,
            project,
            dataset_id,
            steps,
            target_column if validate_target else None,
            check_steps=validate_columns,
            task=task,
        )
    experiment = Experiment(
        project_id=project.id,
        name=_unique_experiment_name(db, project.id, name),
        task=task,
        target=target_column,
        setup_params={},
        created_by=user.id,
    )
    db.add(experiment)
    db.flush()
    spec = PipelineSpec(
        experiment_id=experiment.id,
        dataset_id=dataset_id,
        name=name,
        family_id=str(uuid.uuid4()),
        version=1,
        steps_json=list(steps),
        model_selection_json=dict(model_selection),
        created_by=user.id,
        forked_from_spec_id=forked_from.id if forked_from is not None else None,
        forked_from_version=forked_from.version if forked_from is not None else None,
    )
    db.add(spec)
    db.commit()
    db.refresh(spec)
    return spec


def _live_spec(
    db: Session, spec_id: str, user: CurrentUser, min_role: ProjectRole
) -> tuple[PipelineSpec, Experiment, Project]:
    """Load a non-deleted spec plus its experiment/project, enforcing ``min_role``."""
    return require_spec_role(db, user, spec_id, min_role)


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
    project = _project_for(db, project_id, user, "editor")
    pipeline_name = clean_pipeline_name(payload.name)
    if payload.dataset_id is not None:
        # A dangling id is tolerated (see tests), another workspace's dataset is not.
        dataset = db.get(Dataset, payload.dataset_id)
        if dataset is not None and dataset.workspace_id != project.workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "dataset_not_found", "dataset not found")
    try:
        task = TaskType(payload.task)
    except ValueError as e:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "invalid_task_task_must_be_one_of",
            f"invalid task {payload.task!r}; must be one of {[t.value for t in TaskType]}",
            task=payload.task,
            value=[t.value for t in TaskType],
        ) from e
    check_spec_steps(list(payload.steps))
    selection = checked_selection(payload.model_selection, payload.recipe_variants)
    selection = _new_pipeline_validation(
        db, selection, payload.task, payload.target_column, payload.dataset_id, project.workspace_id
    )
    validate_model_selection(payload.task, selection)
    selection = with_new_pipeline_gap_fill(payload.task, payload.target_column, selection)
    check_validation_columns(
        payload.task,
        selection,
        target=payload.target_column,
        steps=list(payload.steps),
        columns=_dataset_column_names(db, payload.dataset_id, project.workspace_id),
    )
    if task == TaskType.TIME_SERIES:
        # Forecasting steps act on the target series alone or on exogenous
        # columns only (see ``pycaret.steps.time_series``). Checked before the
        # column kinds: its message about the date column is the clearer one.
        check_time_series_steps(
            list(payload.steps),
            payload.target_column,
            date_column=_save_date_column(
                db,
                selection,
                payload.dataset_id,
                project.workspace_id,
                payload.target_column,
            ),
        )
    _check_dataset_step_kinds(
        db,
        payload.dataset_id,
        project.workspace_id,
        list(payload.steps),
        task=payload.task,
        target=payload.target_column,
    )

    # A *live* pipeline with this name is a clean 409; a soft-deleted one must
    # not block reuse of its name (its backing experiment name is taken, which
    # _unique_experiment_name works around).
    clash = db.scalar(
        select(PipelineSpec.id)
        .join(Experiment, Experiment.id == PipelineSpec.experiment_id)
        .where(
            Experiment.project_id == project_id,
            PipelineSpec.name == pipeline_name,
            PipelineSpec.deleted_at.is_(None),
        )
        .limit(1)
    )
    if clash is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "a_pipeline_named_name_already_exists",
            f"a pipeline named {pipeline_name!r} already exists",
            name=pipeline_name,
        )

    # Reuse the existing Experiment-creation path as the backing container
    # (Run.experiment_id is NOT NULL, so every PipelineSpec needs one).
    experiment = Experiment(
        project_id=project_id,
        name=_unique_experiment_name(db, project_id, pipeline_name),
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
        name=pipeline_name,
        family_id=str(uuid.uuid4()),
        version=1,
        steps_json=list(payload.steps),
        model_selection_json=dict(selection),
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
    _project_for(db, project_id, user, "viewer")
    # Latest version per family: fetch all for this project's experiments,
    # keep the max version seen per family_id.
    exp_ids = list(
        db.scalars(select(Experiment.id).where(Experiment.project_id == project_id)).all()
    )
    if not exp_ids:
        return []
    stmt = select(PipelineSpec).where(
        PipelineSpec.experiment_id.in_(exp_ids), PipelineSpec.deleted_at.is_(None)
    )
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
    # Soft-deleted versions stay readable by id (run history links to them).
    spec, _exp, _proj = require_spec_role(db, user, spec_id, "viewer", include_deleted=True)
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
    if exp is None:
        return []
    try:
        require_project_role(db, user, exp.project_id, "viewer")
    except HTTPException as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            # Same answer as an unknown family: no leak of its existence.
            return []
        raise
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
    current, exp, proj = _live_spec(db, spec_id, user, "editor")

    if payload.steps is not None:
        check_spec_steps(list(payload.steps))
    selection_in = payload.model_selection
    if payload.recipe_variants is not None or selection_in is not None:
        # An explicit list replaces the variants; a new selection without any
        # keeps the saved ones.
        base = dict(
            selection_in if selection_in is not None else current.model_selection_json or {}
        )
        if payload.recipe_variants is None and "recipe_variants" not in base:
            base = with_variants(base, (current.model_selection_json or {}).get("recipe_variants"))
        selection_in = checked_selection(base, payload.recipe_variants)
        validate_model_selection(exp.task, selection_in)
    check_validation_columns(
        exp.task,
        selection_in if selection_in is not None else current.model_selection_json,
        target=exp.target,
        steps=list(payload.steps if payload.steps is not None else current.steps_json or []),
        columns=_dataset_column_names(db, current.dataset_id, proj.workspace_id),
    )
    if exp.task == TaskType.TIME_SERIES.value and (
        payload.steps is not None or selection_in is not None
    ):
        check_time_series_steps(
            list(payload.steps if payload.steps is not None else current.steps_json or []),
            exp.target,
            date_column=_save_date_column(
                db,
                selection_in if selection_in is not None else current.model_selection_json,
                current.dataset_id,
                proj.workspace_id,
                exp.target,
            ),
        )
    if payload.steps is not None:
        _check_dataset_step_kinds(
            db,
            current.dataset_id,
            proj.workspace_id,
            list(payload.steps),
            task=exp.task,
            target=exp.target,
        )

    latest = db.execute(
        select(PipelineSpec.version, PipelineSpec.id)
        .where(PipelineSpec.family_id == current.family_id, PipelineSpec.deleted_at.is_(None))
        .order_by(PipelineSpec.version.desc())
        .limit(1)
    ).first()
    latest_version = latest[0] if latest else None
    if payload.expect_latest and latest is not None and latest[1] != current.id:
        # Saved from another tab or person meanwhile: do not bury their version.
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "pipeline_changed_elsewhere",
            "this pipeline has a newer version",
            latest_id=latest[1],
            latest_version=latest[0],
        )

    new_spec = PipelineSpec(
        experiment_id=current.experiment_id,
        dataset_id=current.dataset_id,
        name=(
            current.name
            if payload.name is None or payload.name == current.name
            else clean_pipeline_name(payload.name)
        ),
        family_id=current.family_id,
        version=(latest_version or current.version) + 1,
        steps_json=payload.steps if payload.steps is not None else list(current.steps_json or []),
        model_selection_json=(
            dict(selection_in)
            if selection_in is not None
            else dict(current.model_selection_json or {})
        ),
        created_by=user.id,
        label=clean_label(payload.label),
        forked_from_spec_id=current.forked_from_spec_id,
        forked_from_version=current.forked_from_version,
    )
    db.add(new_spec)
    db.commit()
    db.refresh(new_spec)
    return _serialize_one(db, new_spec)


def clean_label(raw: str | None) -> str | None:
    """A version message trimmed to one line; empty means none."""
    text = " ".join((raw or "").split())
    return text[:140] or None


@router.post(
    "/pipeline-specs/{spec_id}/restore",
    response_model=PipelineSpecResponse,
    status_code=status.HTTP_201_CREATED,
)
def restore_pipeline_spec(
    spec_id: str,
    payload: PipelineSpecRestoreRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineSpecResponse:
    """Save an earlier version again as the newest version of the same pipeline.

    History is never rewritten: the copy is a new row on top of the family.
    """
    current, _exp, _proj = _live_spec(db, spec_id, user, "editor")
    latest = db.execute(
        select(PipelineSpec.version, PipelineSpec.id)
        .where(PipelineSpec.family_id == current.family_id, PipelineSpec.deleted_at.is_(None))
        .order_by(PipelineSpec.version.desc())
        .limit(1)
    ).first()
    if latest is not None and latest[1] == current.id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "pipeline_version_is_latest",
            "this is already the newest version",
            version=current.version,
        )
    new_spec = PipelineSpec(
        experiment_id=current.experiment_id,
        dataset_id=current.dataset_id,
        name=current.name,
        family_id=current.family_id,
        version=(latest[0] if latest else current.version) + 1,
        steps_json=list(current.steps_json or []),
        model_selection_json=dict(current.model_selection_json or {}),
        created_by=user.id,
        label=clean_label(payload.label),
        restored_from_version=current.version,
        forked_from_spec_id=current.forked_from_spec_id,
        forked_from_version=current.forked_from_version,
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
    spec, exp, proj = require_spec_role(db, user, spec_id, "viewer", include_deleted=True)

    steps = list(spec.steps_json or [])
    columns = list(payload.available_columns.keys())
    dtypes = dict(payload.available_columns)
    try:
        if exp.task == TaskType.TIME_SERIES.value:
            # The date column becomes the series' index, never a feature.
            date_column = _save_date_column(
                db, spec.model_selection_json, spec.dataset_id, proj.workspace_id, exp.target
            )
            if date_column:
                from pycaret_server.runs.time_series import (
                    TimeSeriesDataError,
                    check_steps_avoid_date_column,
                )

                for step in steps:
                    try:
                        check_steps_avoid_date_column([step], date_column)
                    except TimeSeriesDataError as e:
                        code, params = coded_params(e)
                        return PipelineSpecValidateResponse(
                            valid=False,
                            errors=[
                                PipelineSpecValidationError(
                                    step_id=str(step.get("id")),
                                    message=str(e),
                                    code=code,
                                    params=params,
                                )
                            ],
                        )
            # Target-series steps are checked apart; "remaining" lists the
            # exogenous columns the forecaster will see.
            target = exp.target or ""
            if target not in columns:
                columns.append(target)
            exogenous, _ = split_time_series_steps(steps, columns, target, dtypes)
            remaining = simulate_schema(
                exogenous, [c for c in columns if c != target], column_dtypes=dtypes
            )
        else:
            remaining = simulate_schema(steps, columns, column_dtypes=dtypes)
    except StepValidationError as e:
        coded = _step_error(e)
        return PipelineSpecValidateResponse(
            valid=False,
            errors=[
                PipelineSpecValidationError(
                    step_id=e.step_id, message=e.message, code=coded.code, params=coded.params
                )
            ],
        )
    variant_errors = _variant_validation_errors(
        payload.recipe_variants
        if payload.recipe_variants is not None
        else (spec.model_selection_json or {}).get("recipe_variants"),
        columns,
        dtypes,
        exp.task,
    )
    if variant_errors:
        return PipelineSpecValidateResponse(
            valid=False, errors=variant_errors, remaining_columns=remaining
        )
    return PipelineSpecValidateResponse(valid=True, remaining_columns=remaining)


def _variant_validation_errors(
    variants: Any, columns: list[str], dtypes: dict[str, str], task: str
) -> list[PipelineSpecValidationError]:
    """Each recipe variant's steps checked against the data like the spec's own.

    A malformed variant list is a 422 (``check_recipe_variants``); a step that
    does not fit the columns is reported with the variant's id.
    """
    errors: list[PipelineSpecValidationError] = []
    for variant in check_recipe_variants(variants):
        try:
            simulate_schema(variant["steps"], list(columns), column_dtypes=dtypes)
        except StepValidationError as e:
            coded = _step_error(e)
            errors.append(
                PipelineSpecValidationError(
                    step_id=e.step_id,
                    message=e.message,
                    code=coded.code,
                    params=coded.params,
                    variant_id=variant["id"],
                )
            )
    return errors


# Rows the preview fits on: enough for imputers / encoders to see realistic
# values, small enough to answer while the user is still in the editor.
PREVIEW_FIT_ROWS = 2000
# Columns shown per sample table; a one-hot step can add hundreds.
PREVIEW_MAX_COLUMNS = 12


def _around_step(
    fitted: Any, frame: pd.DataFrame, chain: list[dict[str, Any]], candidate: dict[str, Any]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """What enters and what leaves ``candidate``, its own effect only.

    The compiled pipeline also fills missing values and encodes leftovers around the
    user's steps; showing their output here would hide what this step does (an
    imputation's "before" would already be filled). The first user step is shown
    against the raw data.
    """
    user_ids = {str(st.get("id")) for st in chain}
    x: Any = frame
    before: Any = frame
    seen_user_step = False
    for name, step in fitted.steps:
        if seen_user_step and name not in user_ids:
            break  # the guards after the last user step
        before = x if seen_user_step else frame
        x = step.transform(x)
        if name in user_ids:
            seen_user_step = True
            if name == str(candidate.get("id")):
                return before, x
    return (before, x) if seen_user_step else (frame, frame)


def _preview_sample(df: pd.DataFrame, columns: list[str], rows: int) -> PipelineStepPreviewSample:
    import json

    shown = [c for c in columns if c in df.columns][:PREVIEW_MAX_COLUMNS]
    if not shown:
        return PipelineStepPreviewSample()
    # ``to_json`` turns NaN into null and numpy / datetime values into JSON.
    payload = json.loads(df[shown].head(rows).to_json(orient="split", date_format="iso"))
    return PipelineStepPreviewSample(columns=[str(c) for c in shown], rows=payload["data"])


@router.post(
    "/pipeline-specs/{spec_id}/preview-step",
    response_model=PipelineStepPreviewResponse,
)
def preview_pipeline_step(
    spec_id: str,
    payload: PipelineStepPreviewRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineStepPreviewResponse:
    """Apply the steps up to ``step_id`` to a sample of the pipeline's data.

    Advisory and side-effect free: nothing is saved, and the steps come from
    the request so the editor can preview a step before adding it. Returns
    the candidate step's input columns before and after it runs, and which
    columns it adds or removes. The same validation as ``/validate`` runs
    first, so a step the server would reject comes back as ``invalid``.
    """
    from pycaret.steps.compiler import compile_pipeline_spec

    spec, exp, proj = require_spec_role(db, user, spec_id, "viewer", include_deleted=True)
    steps = [s for s in payload.steps if isinstance(s, dict)]
    recipe_notes: list[dict[str, Any]] = []
    if payload.recipe is not None:
        # Preview what one model would train with: the candidate is looked up
        # in the steps of its recipe (a variant's own list, or the base steps
        # adapted for the algorithm).
        from pycaret.steps.recipes import RecipeError, is_auto_step, resolve_recipe

        variants = check_recipe_variants(
            payload.recipe_variants
            if payload.recipe_variants is not None
            else (spec.model_selection_json or {}).get("recipe_variants")
        )
        try:
            resolved = resolve_recipe(
                TaskType(exp.task), payload.model_id or "", steps, payload.recipe, variants
            )
        except RecipeError as e:
            model = payload.model_id or ""
            if e.code == "recipe_variant_not_found":
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "recipe_variant_not_found",
                    e.message,
                    model_id=model,
                    variant_id=e.params.get("variant_id", ""),
                ) from e
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "recipe_mode_invalid",
                e.message,
                model_id=model,
                modes=["base", "auto", "custom"],
            ) from e
        steps = [s for s in resolved.steps if not is_auto_step(s)]
        recipe_notes = list(resolved.notes)
    index = next((i for i, s in enumerate(steps) if str(s.get("id")) == payload.step_id), None)
    if index is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "preview_step_not_found",
            f"step {payload.step_id!r} is not in steps",
            step_id=payload.step_id,
        )
    candidate = {**steps[index], "enabled": True}
    prefix = [s for s in steps[:index] if s.get("enabled", True)]
    dtypes = dict(payload.available_columns) if payload.available_columns is not None else None
    target = exp.target or None
    is_forecast = exp.task == TaskType.TIME_SERIES.value

    def invalid(
        step_id: str, message: str, exc: BaseException | None = None
    ) -> PipelineStepPreviewResponse:
        code, params = coded_params(exc) if exc is not None else (None, None)
        return PipelineStepPreviewResponse(
            status="invalid",
            error=PipelineSpecValidationError(
                step_id=step_id, message=message, code=code, params=params
            ),
        )

    data_source_id = _data_source_ids(db, [spec]).get(spec.dataset_id or "")
    df = (
        _execute_frame(db, exp, PipelineSpecExecuteRequest(data_source_id=data_source_id))
        if data_source_id
        else None
    )
    if df is None:
        return PipelineStepPreviewResponse(
            status="unavailable", message="no readable CSV data backs this pipeline's dataset"
        )
    df = df.head(PREVIEW_FIT_ROWS)
    df.columns = [str(c) for c in df.columns]

    y = None
    if is_forecast:
        from pycaret_server.runs.time_series import (
            TimeSeriesDataError,
            check_steps_avoid_date_column,
        )

        date_column = _save_date_column(
            db, spec.model_selection_json, spec.dataset_id, proj.workspace_id, target
        )
        if date_column:
            try:
                check_steps_avoid_date_column([candidate], date_column)
            except TimeSeriesDataError as e:
                return invalid(str(candidate.get("id")), str(e))
        columns = [c for c in df.columns if c != date_column]
        try:
            exogenous, on_target = split_time_series_steps(
                [*prefix, candidate], columns, target or "", dtypes
            )
        except StepValidationError as e:
            return invalid(e.step_id, e.message)
        if any(s is candidate for s in on_target):
            # A target step transforms the series alone, after the earlier target steps.
            frame = df[[target]] if target in df.columns else df.iloc[:, :0]
            prefix, chain = on_target[:-1], on_target
        else:
            frame = df[[c for c in columns if c != target]]
            prefix, chain = exogenous[:-1], exogenous
    else:
        frame = df[[c for c in df.columns if c != target]]
        if target and target in df.columns:
            y = df[target]
        chain = [*prefix, candidate]

    initial = list(frame.columns)
    try:
        simulate_schema(chain, initial, column_dtypes=dtypes)
        before, after = _around_step(
            compile_pipeline_spec(chain, initial).fit(frame, y), frame, chain, candidate
        )
    except StepValidationError as e:
        return invalid(e.step_id, e.message, e)
    except Exception as e:  # noqa: BLE001 - any fit failure is the answer, not a 500
        return invalid(
            str(candidate.get("id")), f"{type(e).__name__}: {e}"[:500], coded_step_failure(e)
        )

    before = pd.DataFrame(before)
    after = pd.DataFrame(after)
    before.columns = [str(c) for c in before.columns]
    after.columns = [str(c) for c in after.columns]
    in_cols, out_cols = list(before.columns), list(after.columns)
    added = [c for c in out_cols if c not in in_cols]
    removed = [c for c in in_cols if c not in out_cols]
    step_cols = [str(c) for c in candidate.get("columns") or []]
    return PipelineStepPreviewResponse(
        status="ok",
        input_columns=in_cols,
        output_columns=out_cols,
        added_columns=added,
        removed_columns=removed,
        before=_preview_sample(before, step_cols, payload.rows),
        after=_preview_sample(after, [c for c in step_cols if c in out_cols] + added, payload.rows),
        sample_rows=len(frame),
        recipe_notes=recipe_notes,
    )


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
    request: Request,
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
    spec, experiment, _proj = _live_spec(db, spec_id, user, "editor")
    if not (payload.sklearn_dataset or payload.data_inline or payload.data_source_id):
        # No data in the body: the pipeline's own dataset (400 only without one).
        payload.data_source_id = _data_source_ids(db, [spec]).get(spec.dataset_id or "")

    model_selection = dict(spec.model_selection_json or {})
    validate_model_selection(experiment.task, model_selection)
    check_validation_columns(
        experiment.task,
        model_selection,
        target=experiment.target,
        steps=list(spec.steps_json or []),
        columns=_execute_columns(db, spec, experiment, payload, model_selection),
    )
    # Forecast horizon / folds and the CV settings are experiment settings,
    # not trial params.
    setup_overrides = {
        **forecast_setup_params(experiment.task, model_selection),
        **validation_setup_params(experiment.task, model_selection),
    }
    _stamp_series_cap(db, setup_overrides, _proj.workspace_id)
    if experiment.task == TaskType.TIME_SERIES.value:
        # Before the column kinds: its message about the date column is the clearer one.
        check_time_series_steps(
            list(spec.steps_json or []),
            experiment.target,
            date_column=_save_date_column(
                db, model_selection, spec.dataset_id, _proj.workspace_id, experiment.target
            ),
        )
        _check_time_series_data(db, spec, experiment, payload, setup_overrides)
    _check_execute_step_kinds(db, spec, experiment, _proj, payload)
    df = _execute_frame(db, experiment, payload)
    if df is not None:
        # Anything that would fail (or mean nothing) on this data is said now,
        # with what to change, instead of once per trial.
        refuse_blocking(
            df,
            task=experiment.task,
            target=experiment.target,
            selection=model_selection,
            setup_params={**(experiment.setup_params or {}), **setup_overrides},
            steps=list(spec.steps_json or []),
        )
    # LLM candidates are priced and confirmed before any run exists.
    from pycaret_server.llm_vs import service as llm_vs

    llm_block = llm_vs.normalize(experiment.task, model_selection)
    llm_prep = None
    if llm_block is not None:
        llm_prep = llm_vs.prepare_execute(
            db,
            user,
            workspace_id=_proj.workspace_id,
            task=experiment.task,
            df=df,
            target=experiment.target,
            setup_params={**(experiment.setup_params or {}), **setup_overrides},
            steps=list(spec.steps_json or []),
            llm=llm_block,
            confirm_usd=payload.llm_confirm_usd,
        )
    plan, model_id, plan_params = run_plan_from_selection(model_selection, experiment.task)
    run_payload = RunCreate(
        plan=plan,
        model_id=model_id,
        plan_params=plan_params,
        sklearn_dataset=payload.sklearn_dataset,
        data_inline=payload.data_inline,
        data_source_id=payload.data_source_id,
        compute_agent_id=payload.compute_agent_id,
        compute_pool_id=payload.compute_pool_id,
    )
    run = dispatch_run(
        db,
        experiment,
        run_payload,
        user_id=user.id,
        pipeline_spec=spec,
        setup_overrides=setup_overrides or None,
    )
    if llm_prep is not None:
        llm_vs.start(db, run.id, _proj.workspace_id, user.id, llm_prep, request.app)
    return _serialise_run(run, db)


@router.post("/pipeline-specs/{spec_id}/preflight", response_model=PipelinePreflightResponse)
def preflight_pipeline_spec(
    spec_id: str,
    payload: PipelinePreflightRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelinePreflightResponse:
    """What is wrong with running this pipeline, before it runs.

    Reads the pipeline's dataset (or the data named in the body) and reports
    every problem with a severity (``block``, ``model``, ``warning``), a coded
    reason and the changes that fix it. ``steps`` / ``model_selection`` may be
    the editor's unsaved ones. ``suitability`` lists the same per algorithm of
    the catalogue, for the Models step. Nothing is saved or trained.
    """
    spec, exp, _proj = require_spec_role(db, user, spec_id, "viewer", include_deleted=True)
    steps = list(payload.steps if payload.steps is not None else spec.steps_json or [])
    selection = dict(
        payload.model_selection
        if payload.model_selection is not None
        else spec.model_selection_json or {}
    )
    data = PipelineSpecExecuteRequest(
        sklearn_dataset=payload.sklearn_dataset,
        data_inline=payload.data_inline,
        data_source_id=payload.data_source_id,
    )
    if not (data.sklearn_dataset or data.data_inline or data.data_source_id):
        data.data_source_id = _data_source_ids(db, [spec]).get(spec.dataset_id or "")
    df = _execute_frame(db, exp, data)
    if df is None:
        return PipelinePreflightResponse(status="unavailable")
    try:
        check_spec_steps(steps)
        validate_model_selection(exp.task, selection)
        setup = {
            **(exp.setup_params or {}),
            **forecast_setup_params(exp.task, selection),
            **validation_setup_params(exp.task, selection),
        }
        _stamp_series_cap(db, setup, _proj.workspace_id)
    except ApiError as e:
        # A setting that is wrong whatever the data is: the only issue to show.
        issue = Issue(
            code=e.code,
            severity="block",
            params=dict(e.params),
            model_id=e.params.get("model_id"),
            step_id=e.params.get("step_id"),
            message=str(e.detail),
        )
        return PipelinePreflightResponse(status="ok", rows=len(df), issues=[issue.to_json()])
    issues = run_preflight(
        df,
        task=exp.task,
        target=exp.target,
        selection=selection,
        setup_params=setup,
        steps=steps,
    )
    fold = setup.get("fold")
    return PipelinePreflightResponse(
        status="ok",
        rows=len(df),
        issues=[i.to_json() for i in issues],
        suitability=suitability(
            df, exp.task, exp.target, int(fold) if isinstance(fold, int) else 10
        )
        if payload.suitability
        else {},
    )


def _check_execute_step_kinds(
    db: Session,
    spec: PipelineSpec,
    experiment: Experiment,
    proj: Project | None,
    payload: PipelineSpecExecuteRequest,
) -> None:
    """422 when a step targets a column kind it cannot process, judged on the run's data.

    Uses the frame the run will train on when it can be read here (object
    columns resolved by sampling), else the linked dataset's stored schema.
    """
    steps = list(spec.steps_json or [])
    if not steps:
        return
    df = _execute_frame(db, experiment, payload)
    if df is not None:
        columns = [str(c) for c in df.columns]
        kinds = {str(c): infer_kind(df[c]) for c in df.columns}
        check_steps_on_kinds(steps, columns, kinds, task=experiment.task, target=experiment.target)
    elif proj is not None:
        _check_dataset_step_kinds(
            db,
            spec.dataset_id,
            proj.workspace_id,
            steps,
            task=experiment.task,
            target=experiment.target,
        )


def _execute_frame(
    db: Session, experiment: Experiment, payload: PipelineSpecExecuteRequest
) -> pd.DataFrame | None:
    """The frame this run will train on, or ``None`` when it cannot be read here.

    Mirrors ``dispatch_run``'s data-source rules; anything it would reject is
    left for it to report.
    """
    from pycaret_server.datasources.uploads import CSV_KINDS
    from pycaret_server.runs.plans import load_csv, load_inline, load_sklearn_dataset

    try:
        if payload.data_inline:
            return load_inline(list(payload.data_inline))
        if payload.data_source_id:
            ds = db.get(DataSource, payload.data_source_id)
            proj = db.get(Project, experiment.project_id)
            if ds is None or proj is None or ds.workspace_id != proj.workspace_id:
                return None
            path = (ds.config or {}).get("path")
            if ds.kind not in CSV_KINDS or not path:
                return None
            return load_csv(path, workspace_id=ds.workspace_id, db=db)
        if payload.sklearn_dataset:
            return load_sklearn_dataset(payload.sklearn_dataset)[0]
    except ValueError:
        return None
    return None


def _execute_columns(
    db: Session,
    spec: PipelineSpec,
    experiment: Experiment,
    payload: PipelineSpecExecuteRequest,
    selection: dict[str, Any],
) -> list[str] | None:
    """Columns of the frame a run with a group column will train on (else ``None``).

    Only read when the selection names a group column, so ordinary runs don't
    pay for loading the data here.
    """
    if not ((selection.get("validation") or {}).get("fold_groups")):
        return None
    df = _execute_frame(db, experiment, payload)
    if df is not None:
        return [str(c) for c in df.columns]
    dataset = db.get(Dataset, spec.dataset_id) if spec.dataset_id else None
    if dataset is not None and payload.data_source_id in (None, dataset.data_source_id):
        proj = db.get(Project, experiment.project_id)
        return _dataset_column_names(db, dataset.id, proj.workspace_id) if proj else None
    return None


def _stamp_series_cap(db: Session, setup: dict[str, Any], workspace_id: str | None) -> None:
    """With a series column, record how many series this workspace may train per run.

    The worker has no user or plan at hand, so the cap travels with the run's
    setup (and its snapshot) like the other data choices.
    """
    from pycaret_server.api.model_selection import SERIES_CAP_SETUP_KEY, SERIES_COLUMN_SETUP_KEY
    from pycaret_server.runs.panel import series_cap

    if setup.get(SERIES_COLUMN_SETUP_KEY):
        setup[SERIES_CAP_SETUP_KEY] = series_cap(db, workspace_id)


def _check_time_series_data(
    db: Session,
    spec: PipelineSpec,
    experiment: Experiment,
    payload: PipelineSpecExecuteRequest,
    setup: dict[str, Any],
) -> None:
    """422 before dispatch when the series cannot be put in time order or is too short.

    Runs the same date-column resolution the worker does (``prepare_time_series_frame``),
    so an ambiguous or step-referenced date column, unreadable dates or
    duplicate timestamps are reported here instead of on every trial. Records
    how the series is ordered in ``setup`` (``TIME_INDEX_SETUP_KEY``), which
    lands on the run snapshot.
    """
    from pycaret_server.api.model_selection import TIME_INDEX_SETUP_KEY, time_series_choices
    from pycaret_server.runs.time_series import TimeSeriesDataError, prepare_time_series_frame

    df = _execute_frame(db, experiment, payload)
    rows: int | None = None
    if df is not None:
        try:
            prepared = prepare_time_series_frame(
                df,
                experiment.target,
                steps=list(spec.steps_json or []),
                **time_series_choices(setup),
            )
        except TimeSeriesDataError as e:
            raise from_exception(status.HTTP_422_UNPROCESSABLE_ENTITY, e) from e
        rows = len(prepared)
        setup[TIME_INDEX_SETUP_KEY] = prepared.attrs.get("time_index")
    else:
        dataset = db.get(Dataset, spec.dataset_id) if spec.dataset_id else None
        if dataset is not None and payload.data_source_id in (None, dataset.data_source_id):
            rows = dataset.row_count
    if rows is None:
        return
    needed = min_rows_for_forecast(setup)
    if rows < needed:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "a_forecast_horizon_of_setup_with_setup2",
            f"a forecast horizon of {setup['fh']} with {setup['fold']} folds needs at least "
            f"{needed} rows; this dataset has {rows}. Lower the horizon or the "
            "number of folds.",
            setup=setup["fh"],
            setup2=setup["fold"],
            needed=needed,
            rows=rows,
        )


@router.post(
    "/pipeline-specs/{spec_id}/clone",
    response_model=PipelineSpecResponse,
    status_code=status.HTTP_201_CREATED,
)
def clone_pipeline_spec(
    spec_id: str,
    payload: PipelineSpecCloneRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineSpecResponse:
    """Duplicate a pipeline as a new family (v1), optionally onto another dataset.

    The copy keeps the source's task, steps and model selection. When
    ``dataset_id`` differs from the source's, the steps' column references
    and the target column are re-validated against that dataset (422 on a
    missing column). An explicit ``target_column`` is validated either way.
    """
    # Clone creates a new family in the same project: a write.
    spec, exp, proj = _live_spec(db, spec_id, user, "editor")
    retargeted = payload.dataset_id is not None and payload.dataset_id != spec.dataset_id
    dataset_id = payload.dataset_id if retargeted else spec.dataset_id
    target = payload.target_column if payload.target_column is not None else exp.target
    new = create_spec_family(
        db,
        user,
        proj,
        name=(payload.name or "").strip() or f"{spec.name[: PIPELINE_NAME_MAX - 7]} (copy)",
        task=exp.task,
        target_column=target,
        dataset_id=dataset_id,
        steps=list(spec.steps_json or []),
        model_selection=dict(spec.model_selection_json or {}),
        # Same dataset as the source: its steps were already valid there, but
        # an explicit target override is always checked.
        validate_columns=retargeted,
        validate_target=retargeted or payload.target_column is not None,
        forked_from=spec,
    )
    return _serialize_one(db, new)


@router.delete("/pipeline-specs/{spec_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_pipeline_spec(
    spec_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Soft-delete the whole family. Runs keep their own snapshots."""
    spec, _exp, _proj = _live_spec(db, spec_id, user, "editor")
    now = datetime.now(UTC)
    for row in db.scalars(select(PipelineSpec).where(PipelineSpec.family_id == spec.family_id)):
        row.deleted_at = now
    db.commit()
