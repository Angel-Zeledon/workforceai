"""Data at scale: large datasets stored as partitioned Parquet, processed out of core.

Route surface (all under ``/api/v1``; tag ``data-scale``):

- ``GET  /workspaces/{id}/scale/limits``            caps, memory budget, engines present.
- ``GET  /data-sources/{id}/scale``                 size facts and the large copies of a source.
- ``POST /data-sources/{id}/scale/materialize``     stream a source to Parquet (202, background).
- ``POST /data-sources/{id}/scale/pushdown-preview`` the SQL and the first rows of a push-down.
- ``GET|DELETE /scale-datasets/{id}``               status / delete a copy.
- ``GET  /scale-datasets/{id}/profile``             out-of-core column statistics (cached).
- ``POST /scale-datasets/{id}/sample-preview``      how a training sample would be drawn.
- ``POST /scale-datasets/{id}/prepare``             an out-of-core data-prep recipe (202).
- ``POST /scale-datasets/{id}/register``            make an output a data source.
- ``GET  /runs/{id}/scale``                         what a run trained on (sample vs all rows).
- ``POST /runs/{id}/trials/{tid}/full-fit``         refit a trial on every row (202).
- ``POST /deployments/{ref}/batch/partitioned``     score a large dataset in partitions (202).
- ``GET  /batch-jobs/{id}/partitions``              progress per partition.
- ``POST /batch-jobs/{id}/resume``                  re-queue failed or stalled partitions.

Reads need workspace membership; writes need ``require_workspace_writer`` (a viewer or a
demo workspace is refused). Every :class:`~pycaret_server.scale.errors.ScaleError` leaves
as a coded ``ApiError`` (see ``request_errors``).
"""

from __future__ import annotations

import importlib.util
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    BatchPrediction,
    DataSource,
    Deployment,
    ScaleDataset,
    Workspace,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.scale import backends, batch, memory, service
from pycaret_server.scale.errors import ScaleError

router = APIRouter(tags=["data-scale"])

#: Optional packages the scale layer can use, and the pip extra that installs each.
_ENGINES = (
    ("duckdb", "duckdb", "core"),
    ("pyarrow", "pyarrow", "core"),
    ("dask", "dask.distributed", "scale-distributed"),
    ("ray", "ray", "scale-ray"),
    ("spark", "pyspark", "spark"),
)

#: Largest page of rows the push-down preview returns.
PREVIEW_ROWS = 50


# ------------------------------------------------------------------ bodies


class MaterializeRequest(BaseModel):
    columns: list[str] = Field(default_factory=list, max_length=500)
    filters: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    group_by: list[str] = Field(default_factory=list, max_length=50)
    aggregations: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    on_cap: str = Field(
        default="fail", description="fail: refuse a source over the row cap; truncate: keep the first rows."
    )


class PushdownPreviewRequest(BaseModel):
    columns: list[str] = Field(default_factory=list, max_length=500)
    filters: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    group_by: list[str] = Field(default_factory=list, max_length=50)
    aggregations: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    limit: int = Field(default=20, ge=1, le=PREVIEW_ROWS)


class SamplePreviewRequest(BaseModel):
    strategy: str = Field(default="auto", max_length=20)
    rows: int | None = Field(default=None, ge=1)
    task: str | None = Field(default=None, max_length=30)
    target: str | None = Field(default=None, max_length=200)
    time_column: str | None = Field(default=None, max_length=200)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)


class PrepareRequest(BaseModel):
    recipe: dict[str, Any] = Field(description="A data-prep recipe whose inputs are all large copies.")
    name: str | None = Field(default=None, max_length=120)


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class FullFitRequest(BaseModel):
    epochs: int | None = Field(default=None, ge=1, le=50)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)


class PartitionedBatchRequest(BaseModel):
    scale_dataset_id: str | None = Field(default=None, max_length=64)
    data_source_id: str | None = Field(default=None, max_length=64)
    backend: str = Field(default="auto", max_length=20)
    partition_rows: int | None = Field(default=None, ge=1_000, le=5_000_000)
    ignore_extra_columns: bool = True
    id_column: str | None = Field(default=None, max_length=200)
    control_pct: int = Field(
        default=0, ge=0, le=50, description="Percent of the rows the rule says yes to held out on purpose."
    )
    target: dict[str, Any] | None = Field(
        default=None, description='{"kind": "dataset"} (default) or a Spark table target.'
    )


# ------------------------------------------------------------------ helpers


def _limit(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(
        request, "scale", str(user.id), s.rate_limit_scale_user, s.rate_limit_scale_window_seconds
    )


def _workspace(db: Session, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    return ws


def _source(db: Session, data_source_id: str) -> DataSource:
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    return ds


def _dataset(db: Session, dataset_id: str) -> ScaleDataset:
    return service.get_dataset(db, dataset_id)


def _batch(db: Session, batch_id: str) -> BatchPrediction:
    b = db.get(BatchPrediction, batch_id)
    if b is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "batch_job_not_found", "batch job not found")
    return b


def _engines() -> list[dict[str, Any]]:
    out = []
    for name, module, extra in _ENGINES:
        try:
            found = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            found = False
        out.append({"name": name, "available": found, "extra": extra})
    return out


def _json_rows(table: Any, limit: int) -> tuple[list[str], list[list[Any]]]:
    frame = table.slice(0, limit).to_pandas()
    cols = [str(c) for c in frame.columns]
    rows = frame.astype(object).where(frame.notna(), None).values.tolist()
    return cols, rows


# ------------------------------------------------------------------ limits


@router.get("/workspaces/{workspace_id}/scale/limits")
def scale_limits(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """What large datasets may hold here, the memory budget and the engines installed."""
    ws = _workspace(db, workspace_id)
    _require_access(user, db, ws.id)
    s = get_settings()
    return {
        "max_rows": service.rows_cap(db, ws.id),
        "max_batch_rows": batch.rows_cap(db, ws.id),
        "partition_rows": int(s.scale_partition_rows),
        "batch_partition_rows": int(s.scale_batch_partition_rows),
        "automl_sample_rows": int(s.scale_automl_sample_rows),
        "automl_sample_max_rows": int(s.scale_automl_sample_max_rows),
        "max_active_jobs": int(s.scale_max_active_jobs_per_workspace),
        "memory_budget_bytes": memory.budget_bytes(),
        "engines": _engines(),
        "backends": backends.catalogue(),
    }


# ------------------------------------------------------------------ a data source


@router.get("/data-sources/{data_source_id}/scale")
def source_scale(
    data_source_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Large-data facts of a source: its active copy, its other copies, memory estimate."""
    ds = _source(db, data_source_id)
    _require_access(user, db, ds.workspace_id)
    from pycaret_server import bi_security

    bi_security.guard_user_raw(db, user, ds.workspace_id, ds.id)
    active = service.active_dataset(db, ds)
    copies = db.scalars(
        select(ScaleDataset)
        .where(ScaleDataset.data_source_id == ds.id)
        .order_by(ScaleDataset.created_at.desc())
        .limit(10)
    ).all()
    from pycaret_server.scale.extract import supports_pushdown

    return {
        "data_source_id": ds.id,
        "kind": ds.kind,
        "can_prepare": ds.kind not in ("images", "parquet_dataset"),
        "supports_pushdown": supports_pushdown(ds.kind),
        "active": service.serialise(active) if active is not None else None,
        "copies": [service.serialise(c) for c in copies],
        "max_rows": service.rows_cap(db, ds.workspace_id),
        "memory_budget_bytes": memory.budget_bytes(),
    }


@router.post("/data-sources/{data_source_id}/scale/materialize", status_code=status.HTTP_202_ACCEPTED)
def materialize(
    data_source_id: str,
    payload: MaterializeRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Stream the source into partitioned Parquet in the background.

    Filters and a column list run in the database where the source supports it.
    Poll ``GET /scale-datasets/{id}`` until ``status`` is ``ready`` or ``failed``.
    """
    ds = _source(db, data_source_id)
    require_workspace_writer(user, db, ds.workspace_id)
    _limit(request, user)
    spec = {
        k: v
        for k, v in {
            "columns": payload.columns,
            "filters": payload.filters,
            "group_by": payload.group_by,
            "aggregations": payload.aggregations,
        }.items()
        if v
    }
    row = service.start_materialize(db, ds, user_id=user.id, spec=spec, on_cap=payload.on_cap)
    return service.serialise(row)


@router.post("/data-sources/{data_source_id}/scale/pushdown-preview")
def pushdown_preview(
    data_source_id: str,
    payload: PushdownPreviewRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """The SQL a push-down would run in the database and its first rows (read only)."""
    from pycaret_server.api.connections import resolve_datasource_read, safe_driver_error
    from pycaret_server.datasources import get_driver
    from pycaret_server.scale import extract

    ds = _source(db, data_source_id)
    _require_access(user, db, ds.workspace_id)
    _limit(request, user)
    if not extract.supports_pushdown(ds.kind):
        raise ScaleError(
            "scale_pushdown_unsupported",
            "This kind of data source cannot run filters or aggregations in the database.",
            kind=ds.kind,
        )
    spec = {
        "columns": payload.columns,
        "filters": payload.filters,
        "group_by": payload.group_by,
        "aggregations": payload.aggregations,
    }
    config, secret = resolve_datasource_read(db, ds)
    driver = get_driver(ds.kind)
    known = service._known_columns(driver, config, secret, ds)  # noqa: SLF001
    pushdown = extract.parse_pushdown(spec, known)
    sql = None
    if ds.kind in extract.DBAPI_KINDS or ds.kind == "spark":
        sql = extract.build_pushdown_sql(
            extract.dialect_of(ds.kind), extract.base_query(ds.kind, config), pushdown
        )
    try:
        for table in extract.iter_source_tables(
            ds.kind,
            driver,
            config,
            secret,
            chunk_rows=payload.limit,
            pushdown=pushdown,
            max_rows=payload.limit,
        ):
            columns, rows = _json_rows(table, payload.limit)
            return {"sql": sql, "columns": columns, "rows": rows, "pushdown": pushdown.as_dict()}
    except ScaleError:
        raise
    except Exception as exc:  # noqa: BLE001 - drivers raise anything
        code = getattr(exc, "code", None)
        if isinstance(code, str) and code:
            raise
        raise ScaleError(
            "scale_extract_failed",
            safe_driver_error(exc, "read the data source"),
            reason=type(exc).__name__,
        ) from exc
    return {"sql": sql, "columns": [], "rows": [], "pushdown": pushdown.as_dict()}


# ------------------------------------------------------------------ a large dataset


@router.get("/scale-datasets/{dataset_id}")
def get_scale_dataset(
    dataset_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Status, size, partitions and the memory estimate of a large dataset."""
    row = _dataset(db, dataset_id)
    _require_access(user, db, row.workspace_id)
    return service.serialise(row)


@router.delete("/scale-datasets/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_scale_dataset(
    dataset_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    """Delete a large dataset and its Parquet parts (refused while a job is using it)."""
    row = _dataset(db, dataset_id)
    require_workspace_writer(user, db, row.workspace_id)
    if row.status in service.ACTIVE:
        raise ScaleError(
            "scale_dataset_busy", "This large dataset is still being built.", status=409
        )
    if service._in_use(db, row.id):  # noqa: SLF001
        raise ScaleError(
            "scale_dataset_in_use", "A batch prediction is still reading this dataset.", status=409
        )
    registered = (
        db.get(DataSource, row.data_source_id)
        if row.data_source_id and row.origin != "extract"
        else None
    )
    service.delete_files(row)
    if registered is not None and registered.kind == "parquet_dataset":
        db.delete(registered)
    if row.data_source_id and row.origin == "extract":
        src = db.get(DataSource, row.data_source_id)
        if src is not None and (src.config or {}).get("scale_dataset_id") == row.id:
            cfg = dict(src.config or {})
            cfg.pop("scale_dataset_id", None)
            src.config = cfg
    db.delete(row)
    db.commit()


@router.get("/scale-datasets/{dataset_id}/profile")
def scale_profile(
    dataset_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    refresh: bool = False,
) -> dict:
    """Column statistics computed partition by partition (never loads the table)."""
    from pycaret_server.scale import profile as scale_profile_mod

    row = _dataset(db, dataset_id)
    _require_access(user, db, row.workspace_id)
    from pycaret_server import bi_security

    # Column statistics are raw facts (min / max / samples): closed to viewers under row security.
    bi_security.guard_user_raw(db, user, row.workspace_id, row.data_source_id)
    stats = dict(row.stats_json or {})
    cached = stats.get("profile")
    if cached and not refresh:
        return {**cached, "cached": True}
    _limit(request, user)
    pds = service.partitioned(row)
    result = scale_profile_mod.profile(pds)
    stats["profile"] = result
    row.stats_json = stats
    db.commit()
    return {**result, "cached": False}


@router.post("/scale-datasets/{dataset_id}/sample-preview")
def sample_preview(
    dataset_id: str,
    payload: SamplePreviewRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """How a training sample would be drawn: strategy, size and class mix before / after."""
    from pycaret_server.scale import sampling

    row = _dataset(db, dataset_id)
    _require_access(user, db, row.workspace_id)
    from pycaret_server import bi_security

    bi_security.guard_user_raw(db, user, row.workspace_id, row.data_source_id)
    _limit(request, user)
    pds = service.partitioned(row)
    rows = int(payload.rows or get_settings().scale_automl_sample_rows)
    p = sampling.plan(
        pds,
        rows=rows,
        strategy=payload.strategy,
        task=payload.task,
        target=payload.target,
        time_column=payload.time_column,
        seed=payload.seed,
    )
    return sampling.public_plan(p)


@router.post("/scale-datasets/{dataset_id}/training-sample", status_code=status.HTTP_202_ACCEPTED)
def training_sample(
    dataset_id: str,
    payload: SamplePreviewRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Draw the training sample of a big dataset in a background job.

    A run on a dataset over ``scale_sync_sample_max_rows`` rows needs its sample drawn first
    (otherwise it answers 409 ``scale_sample_not_ready``). Send the same ``rows`` / ``strategy`` /
    ``target`` / ``time_column`` / ``seed`` the run will use; ``ready: true`` means the run can
    start now. Call again to poll.
    """
    from pycaret_server.scale import training

    row = _dataset(db, dataset_id)
    require_workspace_writer(user, db, row.workspace_id)
    _limit(request, user)
    options = {
        k: v
        for k, v in {
            "rows": payload.rows,
            "strategy": payload.strategy,
            "time_column": payload.time_column,
            "seed": payload.seed,
        }.items()
        if v is not None
    }
    return training.start_sample(
        db, row, task=str(payload.task or ""), target=payload.target, options=options
    )


@router.post("/scale-datasets/{dataset_id}/prepare", status_code=status.HTTP_202_ACCEPTED)
def prepare(
    dataset_id: str,
    payload: PrepareRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Run a data-prep recipe out of core; the result is a new large dataset (202)."""
    from pycaret_server.scale import recipes

    row = _dataset(db, dataset_id)
    require_workspace_writer(user, db, row.workspace_id)
    _limit(request, user)
    out = recipes.start_prepare(
        db, row.workspace_id, payload.recipe, user_id=user.id, name=payload.name
    )
    return service.serialise(out)


@router.post("/scale-datasets/{dataset_id}/register", status_code=status.HTTP_201_CREATED)
def register(
    dataset_id: str,
    payload: RegisterRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Make a ready output (recipe or batch result) a data source of kind ``parquet_dataset``."""
    from pycaret_server.api.data_sources import _serialise as serialise_source

    row = _dataset(db, dataset_id)
    require_workspace_writer(user, db, row.workspace_id)
    ds = service.register_as_source(db, row, name=payload.name, user_id=user.id)
    return serialise_source(ds)


# ------------------------------------------------------------------ runs


@router.get("/runs/{run_id}/scale")
def run_scale(run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """What a run trained on: sample vs all rows, and which algorithms can refit on all rows."""
    from pycaret_server.api.runs import _run_access
    from pycaret_server.scale.training import support_table

    run = _run_access(run_id, user, db, "viewer")
    snap = run.snapshot or {}
    info = snap.get("scale")
    task = str(snap.get("task") or snap.get("task_type") or "").lower()
    if not info:
        return {"large_data": False, "task": task or None}
    return {
        "large_data": True,
        "task": task or None,
        "sample": info,
        "full_data_models": support_table(task) if task else [],
    }


@router.post(
    "/runs/{run_id}/trials/{trial_id}/full-fit", status_code=status.HTTP_202_ACCEPTED
)
def full_fit_trial(
    run_id: str,
    trial_id: str,
    payload: FullFitRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Refit a trial's algorithm on every row of the run's large dataset (new ``full_data`` trial).

    The preprocessing fitted on the sample is kept; ten percent of the rows are held out
    to measure the new model. Only some algorithms support it (see ``GET /runs/{id}/scale``).
    """
    from pycaret_server.api.runs import (
        _build_action_spec_from_trial,
        _check_action_quota,
        _submit_action,
        _trial_access,
    )
    from pycaret_server.scale.training import method_for

    r, t = _trial_access(run_id, trial_id, user, db, "editor", loads=True)
    _limit(request, user)
    if r.status != "succeeded":
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "run_status_is_status_only_succeeded_runs_2",
            f"run status is {r.status!r}; only succeeded runs can be tuned against",
            status_=r.status,
        )
    snap = r.snapshot or {}
    info = snap.get("scale") or {}
    if not info.get("dataset_id"):
        raise ScaleError(
            "scale_run_not_large",
            "This run did not train on a sample of a large dataset.",
            status=409,
        )
    task = str(snap.get("task") or snap.get("task_type") or "").lower()
    if method_for(task, t.model_id) is None:
        raise ScaleError(
            "scale_full_fit_unsupported",
            "This algorithm cannot be refit on all rows; it trains on the sample only.",
            status=422,
            model_id=str(t.model_id or "")[:40],
        )
    row = service.get_dataset(db, str(info["dataset_id"]))
    if row.status != "ready":
        raise ScaleError(
            "scale_dataset_not_ready", "This large dataset is not ready yet.", status=409
        )
    params = {"scale_dataset_id": row.id, "seed": payload.seed}
    if payload.epochs:
        params["epochs"] = payload.epochs
    spec = _build_action_spec_from_trial(r, t, action="full_fit", action_params=params, db=db)
    if spec.workspace_id != row.workspace_id:
        raise ScaleError(
            "scale_dataset_not_found", "Large dataset not found.", status=404
        )
    _check_action_quota(db, spec, user.id)
    _submit_action(spec)
    return {"action": "full_fit", "run_id": run_id, "source_trial_id": trial_id, "status": "queued"}


# ------------------------------------------------------------------ partitioned batch


def _get_deployment(db: Session, ref: str) -> Deployment:
    from pycaret_server.api.batch_predictions import _get_deployment as get

    return get(db, ref)


@router.post("/deployments/{deployment_ref}/batch/partitioned", status_code=status.HTTP_202_ACCEPTED)
def create_partitioned_batch(
    deployment_ref: str,
    payload: PartitionedBatchRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Score a large dataset in partitions, in parallel and resumable (202).

    Name the large dataset (``scale_dataset_id``) or a data source that has one
    (``data_source_id``). The result is a partitioned output dataset; a single file is
    also written when it is small enough. Poll ``GET /batch-jobs/{id}`` and
    ``GET /batch-jobs/{id}/partitions``.
    """
    from pycaret_server.api.batch_predictions import _serialise as serialise_batch
    from pycaret_server.scale.training import training_copy

    d = _get_deployment(db, deployment_ref)
    require_workspace_writer(user, db, d.workspace_id)
    _limit(request, user)
    if d.status != "active":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deployment_status_is_status_cannot_serve",
            f"deployment status is {d.status!r}; cannot serve",
            status_=d.status,
        )
    if bool(payload.scale_dataset_id) == bool(payload.data_source_id):
        raise ScaleError(
            "scale_batch_input_required",
            "Give either scale_dataset_id or data_source_id.",
        )
    if payload.scale_dataset_id:
        row = service.get_dataset(db, payload.scale_dataset_id, d.workspace_id)
    else:
        src = _source(db, str(payload.data_source_id))
        if src.workspace_id != d.workspace_id:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found"
            )
        found = training_copy(db, src, None)
        if found is None:
            raise ScaleError(
                "scale_source_not_prepared",
                "Prepare this data source for large data before scoring it in partitions.",
                status=409,
            )
        row = found
    b = batch.start(
        db,
        d,
        row,
        user_id=user.id,
        backend=payload.backend,
        ignore_extra_columns=payload.ignore_extra_columns,
        id_column=payload.id_column,
        target=payload.target,
        partition_rows=payload.partition_rows,
        control_pct=payload.control_pct,
    )
    db.refresh(b)
    return {**serialise_batch(b), "progress": batch.progress(db, b.id)}


@router.get("/batch-jobs/{batch_id}/partitions")
def batch_partitions(
    batch_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Progress of a partitioned batch: totals and one entry per partition."""
    b = _batch(db, batch_id)
    _require_access(user, db, b.workspace_id)
    if b.input_format != batch.INPUT_FORMAT:
        raise ScaleError(
            "scale_batch_not_partitioned", "This batch prediction is not a partitioned one."
        )
    batch.requeue_expired(db, b.id)
    return {
        "batch_id": b.id,
        "status": b.status,
        "progress": batch.progress(db, b.id),
        "partitions": batch.partitions(db, b.id),
        "output_dataset_id": ((b.options or {}).get("scale") or {}).get("output_dataset_id"),
    }


@router.post("/batch-jobs/{batch_id}/resume", status_code=status.HTTP_202_ACCEPTED)
def resume_batch(
    batch_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Re-queue the failed and stalled partitions of a partitioned batch; finished ones stay."""
    b = _batch(db, batch_id)
    require_workspace_writer(user, db, b.workspace_id)
    _limit(request, user)
    requeued = batch.resume(db, b)
    return {"batch_id": b.id, "requeued": requeued, "progress": batch.progress(db, b.id)}
