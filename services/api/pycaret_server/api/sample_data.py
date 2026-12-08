"""Sample / bundled CSV datasets.

The PyCaret repo ships a catalog of small public datasets under
``<repo>/datasets/`` with an ``index.csv`` describing each one. They're
the same files the 3.x ``get_data(name)`` helper has always served.

This module exposes:

- ``GET /sample-datasets`` — list of bundled samples with metadata
  (task type, target column, instance + attribute count, missing flag).
- ``POST /workspaces/{ws}/data-sources/from-sample`` — registers a
  bundled sample as a workspace ``DataSource`` (``kind="csv_upload"``,
  ``config.path`` pointing at the bundled CSV path; ``config.source =
  "sample"`` flag so the UI can render a badge).

The on-disk CSVs are read-only — DataSource rows referencing them are
just pointers; profile / refresh / EDA all reuse the existing
csv_upload driver.
"""

from __future__ import annotations

import csv
import hashlib
import os
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import (
    READ_ONLY_WORKSPACE_ROLES,
    require_workspace_writer,
    visible_project_ids,
)
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    Dataset,
    DataSource,
    Experiment,
    PipelineSpec,
    Project,
    ProjectMember,
    Run,
    Workspace,
    get_db,
)
from pycaret_server.errors import ApiError

router = APIRouter(tags=["sample-datasets"])


# ──────────────────────────────────────────────── filesystem resolution


def _datasets_dir() -> Path:
    """Find ``<repo>/datasets/`` containing ``index.csv``.

    Resolution order:
      1. ``PYCARET_SAMPLE_DATASETS_DIR`` env var (absolute path).
      2. Walk parents of this file looking for ``datasets/index.csv``.
    """
    env = os.environ.get("PYCARET_SAMPLE_DATASETS_DIR")
    if env:
        p = Path(env).expanduser().resolve()
        if (p / "index.csv").is_file():
            return p
        raise RuntimeError(f"PYCARET_SAMPLE_DATASETS_DIR={env!r} does not contain index.csv")
    here = Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "datasets" / "index.csv"
        if cand.is_file():
            return parent / "datasets"
    raise RuntimeError(
        "could not locate datasets/index.csv anywhere up the tree; "
        "set PYCARET_SAMPLE_DATASETS_DIR to the absolute path"
    )


# ──────────────────────────────────────────────── catalog


class SampleDataset(BaseModel):
    name: str
    data_types: str
    default_task: str
    target_1: str | None
    target_2: str | None
    instances: int
    attributes: int
    has_missing: bool
    size_bytes: int | None
    available: bool  # True iff <name>.csv exists on disk


@lru_cache(maxsize=1)
def _read_catalog() -> list[SampleDataset]:
    """Parse ``index.csv`` once per process. Cached — the file is read-only."""
    root = _datasets_dir()
    index = root / "index.csv"
    out: list[SampleDataset] = []
    with index.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = (row.get("Dataset") or "").strip()
            if not name:
                continue
            csv_path = root / f"{name}.csv"
            available = csv_path.is_file()
            try:
                size = csv_path.stat().st_size if available else None
            except OSError:
                size = None
            t1 = (row.get("Target Variable 1") or "").strip()
            t2 = (row.get("Target Variable 2") or "").strip()
            out.append(
                SampleDataset(
                    name=name,
                    data_types=(row.get("Data Types") or "").strip(),
                    default_task=(row.get("Default Task") or "").strip(),
                    target_1=None if t1 in {"", "None"} else t1,
                    target_2=None if t2 in {"", "None"} else t2,
                    instances=int(row.get("# Instances") or 0),
                    attributes=int(row.get("# Attributes") or 0),
                    has_missing=(row.get("Missing Values") or "").strip().upper() == "Y",
                    size_bytes=size,
                    available=available,
                )
            )
    return out


@router.get("/sample-datasets")
def list_sample_datasets(user: CurrentUser) -> list[SampleDataset]:  # noqa: ARG001 — auth-gate
    """Return the bundled sample-dataset catalog."""
    return _read_catalog()


# ──────────────────────────────────────────────── register-as-DataSource


def _add_sample_data_source(
    db: Session,
    user_id: str,
    workspace_id: str,
    sample: SampleDataset,
    display_name: str,
) -> DataSource:
    """Stage a ``DataSource`` row for *sample* (flushed, **not** committed).

    Shared by ``from-sample`` and the one-click quickstart so the latter can
    commit the data source together with its project and pipeline.
    """
    from pycaret_server.billing.plans import check_dataset_count

    check_dataset_count(db, workspace_id)
    csv_path = (_datasets_dir() / f"{sample.name}.csv").resolve()

    # Reject collisions explicitly so the UI can render a clear message
    # instead of a generic DB-uniqueness 500.
    existing = db.scalar(
        select(DataSource).where(
            DataSource.workspace_id == workspace_id, DataSource.name == display_name
        )
    )
    if existing is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "data_source_display_name_already_exists_in",
            f"data source {display_name!r} already exists in this workspace",
            display_name=display_name,
        )

    # Quick metadata for the row card without re-parsing the CSV.
    try:
        size_bytes = csv_path.stat().st_size
    except OSError:
        size_bytes = None
    sha256: str | None = None
    try:
        h = hashlib.sha256()
        with csv_path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        sha256 = h.hexdigest()
    except OSError:
        sha256 = None

    ds = DataSource(
        workspace_id=workspace_id,
        name=display_name,
        kind="csv_upload",
        description=f"Bundled sample · {sample.default_task}"
        + (f" · target={sample.target_1}" if sample.target_1 else ""),
        config={
            "path": str(csv_path),
            "source": "sample",
            "sample_name": sample.name,
            "sample_task": sample.default_task,
            "sample_target": sample.target_1,
            "size_bytes": size_bytes,
            "sha256": sha256,
            "rows": sample.instances,
            "columns": None,  # filled by the refresh / profile path on first read
            "uploaded_at": datetime.now(UTC).isoformat(),
        },
        created_by=user_id,
    )
    db.add(ds)
    db.flush()
    return ds


class FromSampleRequest(BaseModel):
    sample_name: str
    name: str | None = None  # override workspace-display name; default = sample_name


@router.post(
    "/workspaces/{workspace_id}/data-sources/from-sample",
    status_code=status.HTTP_201_CREATED,
)
def register_sample_as_data_source(
    workspace_id: str,
    payload: FromSampleRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Register a bundled sample as a workspace DataSource.

    Mirrors the upload-CSV flow but skips the disk-write: the file
    already exists in the bundled tree, so ``config.path`` points
    directly at it. ``config.source = "sample"`` and ``config.sample_name``
    let the UI render a "sample" badge + offer revert / re-add UX later.
    """
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    require_workspace_writer(user, db, workspace_id)

    catalog = {s.name: s for s in _read_catalog()}
    sample = catalog.get(payload.sample_name)
    if sample is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "sample_dataset_sample_name_not_found_in",
            f"sample dataset {payload.sample_name!r} not found in catalog",
            sample_name=payload.sample_name,
        )
    if not sample.available:
        raise ApiError(
            status.HTTP_410_GONE,
            "sample_dataset_sample_name_is_in_the",
            f"sample dataset {payload.sample_name!r} is in the index but the CSV is missing on disk",
            sample_name=payload.sample_name,
        )

    display_name = (payload.name or sample.name).strip()
    if not display_name:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "name_must_be_non_empty", "name must be non-empty"
        )
    ds = _add_sample_data_source(db, user.id, workspace_id, sample, display_name)
    db.commit()
    db.refresh(ds)

    return {
        "id": ds.id,
        "workspace_id": ds.workspace_id,
        "name": ds.name,
        "kind": ds.kind,
        "description": ds.description,
        "config": dict(ds.config or {}),
        "created_at": ds.created_at,
        "created_by": ds.created_by,
    }


# ──────────────────────────────────────────────── one-click quickstart


class QuickstartSampleRequest(BaseModel):
    sample_name: str = "diabetes"


class QuickstartSampleResponse(BaseModel):
    project_id: str
    project_name: str
    data_source_id: str
    dataset_id: str
    pipeline_spec_id: str


def _quickstart_task(default_task: str) -> str | None:
    """Map a catalog ``Default Task`` onto a Pipeline Studio task, or ``None``."""
    head = default_task.strip().lower()
    if head.startswith("classification"):
        return "classification"
    if head.startswith("regression"):
        return "regression"
    return None


def _unique_project_name(db: Session, workspace_id: str, base: str) -> str:
    taken = set(db.scalars(select(Project.name).where(Project.workspace_id == workspace_id)))
    if base not in taken:
        return base
    n = 2
    while f"{base} ({n})" in taken:
        n += 1
    return f"{base} ({n})"


def _stage_quickstart(
    db: Session,
    user_id: str,
    workspace_id: str,
    sample: SampleDataset,
    task: str,
    *,
    target: str | None = None,
    steps: list[dict] | None = None,
    model_selection: dict | None = None,
    project_name: str | None = None,
    pipeline_name: str | None = None,
    description: str | None = None,
    client_id: str | None = None,
) -> QuickstartSampleResponse:
    """Stage and commit every quickstart row in a single transaction.

    The keyword arguments let the use-case template gallery reuse this flow
    with its own target, preprocessing steps and model selection; the defaults
    keep the plain sample quickstart unchanged.
    """
    ds = db.scalar(
        select(DataSource).where(
            DataSource.workspace_id == workspace_id, DataSource.name == sample.name
        )
    )
    if ds is not None and (ds.config or {}).get("sample_name") != sample.name:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "data_source_name_already_exists_in_this",
            f"data source {sample.name!r} already exists in this workspace",
            name=sample.name,
        )
    if ds is None:
        ds = _add_sample_data_source(db, user_id, workspace_id, sample, sample.name)

    csv_path = _datasets_dir() / f"{sample.name}.csv"
    try:
        with csv_path.open(encoding="utf-8-sig", newline="") as f:
            columns = next(csv.reader(f), [])
    except OSError as exc:
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "could_not_read_the_header_of_sample",
            f"could not read the header of sample dataset {sample.name!r}: {exc}",
            name=sample.name,
            exc=exc,
        ) from exc
    prior = db.scalar(
        select(Dataset.version)
        .where(Dataset.data_source_id == ds.id)
        .order_by(Dataset.version.desc())
        .limit(1)
    )
    dataset = Dataset(
        workspace_id=workspace_id,
        data_source_id=ds.id,
        version=(prior or 0) + 1,
        name=ds.name,
        schema_json={"columns": [{"name": c} for c in columns], "sample_rows": []},
        row_count=sample.instances,
        byte_count=sample.size_bytes,  # nullable column
        created_by=user_id,
    )
    db.add(dataset)

    from pycaret_server.billing.account_limits import check_project_create

    check_project_create(db, workspace_id)
    project = Project(
        workspace_id=workspace_id,
        name=_unique_project_name(db, workspace_id, project_name or f"Sample - {sample.name}"),
        description=description or f"Created from the bundled {sample.name} sample dataset.",
        created_by=user_id,
        client_id=client_id,
    )
    db.add(project)
    db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=user_id, role="owner"))

    pipeline_name = pipeline_name or f"{sample.name} baseline"
    experiment = Experiment(
        project_id=project.id,
        name=f"pipeline-studio:{pipeline_name}",
        task=task,
        target=target if target is not None else sample.target_1,
        setup_params={},
        created_by=user_id,
    )
    db.add(experiment)
    db.flush()

    spec = PipelineSpec(
        experiment_id=experiment.id,
        dataset_id=dataset.id,
        name=pipeline_name,
        family_id=str(uuid.uuid4()),
        version=1,
        steps_json=list(steps or []),
        model_selection_json=model_selection or {"mode": "single", "model_id": "lr"},
        created_by=user_id,
    )
    db.add(spec)
    db.commit()
    return QuickstartSampleResponse(
        project_id=project.id,
        project_name=project.name,
        data_source_id=ds.id,
        dataset_id=dataset.id,
        pipeline_spec_id=spec.id,
    )


@router.post(
    "/workspaces/{workspace_id}/quickstart/sample",
    response_model=QuickstartSampleResponse,
    status_code=status.HTTP_201_CREATED,
)
def quickstart_sample(
    workspace_id: str,
    payload: QuickstartSampleRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> QuickstartSampleResponse:
    """Create a sample data source, dataset, project and pipeline in one commit.

    Everything is staged in a single transaction: if any step fails nothing is
    persisted. An existing data source registered from the same sample is
    reused. Names are chosen with select-then-insert, so a concurrent request
    can win the unique constraint; that is retried once (re-picking names)
    before answering 409.
    """
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    member = _require_access(user, db, workspace_id)
    if member is not None and member.role in READ_ONLY_WORKSPACE_ROLES:
        # Creates a project owned by the caller: not for read-only roles.
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "your_workspace_role_cannot_create_projects",
            "your workspace role cannot create projects",
        )

    sample = {s.name: s for s in _read_catalog()}.get(payload.sample_name)
    if sample is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "sample_dataset_sample_name_not_found_in",
            f"sample dataset {payload.sample_name!r} not found in catalog",
            sample_name=payload.sample_name,
        )
    if not sample.available:
        raise ApiError(
            status.HTTP_410_GONE,
            "sample_dataset_sample_name_is_in_the",
            f"sample dataset {payload.sample_name!r} is in the index but the CSV is missing on disk",
            sample_name=payload.sample_name,
        )
    task = _quickstart_task(sample.default_task)
    if task is None or not sample.target_1:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "sample_dataset_name_default_task_has_no",
            f"sample dataset {sample.name!r} ({sample.default_task}) has no supervised "
            "target; pick a classification or regression sample",
            name=sample.name,
            default_task=sample.default_task,
        )

    for attempt in range(2):
        try:
            return _stage_quickstart(db, user.id, workspace_id, sample, task)
        except IntegrityError:
            db.rollback()
            if attempt == 1:
                break
    raise ApiError(
        status.HTTP_409_CONFLICT,
        "another_request_is_creating_the_same_sample",
        "another request is creating the same sample project right now; try again",
    )


# ──────────────────────────────────────────────── onboarding progress


class OnboardingResponse(BaseModel):
    datasets: int
    pipelines: int
    runs: int
    succeeded_run_id: str | None
    first_project_id: str | None
    first_pipeline_spec_id: str | None


@router.get("/workspaces/{workspace_id}/onboarding", response_model=OnboardingResponse)
def get_onboarding(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> OnboardingResponse:
    """Aggregate first-run progress with COUNT / LIMIT-1 queries.

    ``datasets`` counts every data source in the workspace (CSV / Excel /
    Parquet uploads and registered database or remote sources), matching
    ``GET /workspaces/{id}/data-sources``.
    """
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_access(user, db, workspace_id)

    datasets = db.scalar(
        select(func.count()).select_from(DataSource).where(DataSource.workspace_id == workspace_id)
    )
    # Only count projects the caller can read (private projects stay hidden).
    visible = visible_project_ids(db, user, workspace_id)
    project_filter = [Project.workspace_id == workspace_id]
    if visible is not None:
        project_filter.append(Project.id.in_(visible))
    spec_scope = (
        select(PipelineSpec.id, Project.id.label("project_id"))
        .join(Experiment, PipelineSpec.experiment_id == Experiment.id)
        .join(Project, Experiment.project_id == Project.id)
        .where(*project_filter)
    )
    pipelines = db.scalar(select(func.count()).select_from(spec_scope.subquery()))
    first_spec = db.execute(spec_scope.order_by(PipelineSpec.created_at).limit(1)).first()
    first_project_id = db.scalar(
        select(Project.id).where(*project_filter).order_by(Project.created_at).limit(1)
    )
    run_scope = (
        select(Run.id)
        .join(Experiment, Run.experiment_id == Experiment.id)
        .join(Project, Experiment.project_id == Project.id)
        .where(*project_filter)
    )
    runs = db.scalar(select(func.count()).select_from(run_scope.subquery()))
    succeeded = db.scalar(
        run_scope.where(Run.status == "succeeded").order_by(Run.created_at).limit(1)
    )
    return OnboardingResponse(
        datasets=datasets or 0,
        pipelines=pipelines or 0,
        runs=runs or 0,
        succeeded_run_id=succeeded,
        first_project_id=first_spec.project_id if first_spec else first_project_id,
        first_pipeline_spec_id=first_spec.id if first_spec else None,
    )
