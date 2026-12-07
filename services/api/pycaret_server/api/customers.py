"""Customer pack: analytics and prediction tables from an orders table.

- ``POST /workspaces/{ws}/customers/example`` creates an example orders dataset.
- ``POST /data-sources/{id}/customers/analyze`` key numbers, RFM segments, ABC,
  cohorts and an overdue watch list (no model is trained).
- ``POST /data-sources/{id}/customers/export`` the same, per customer, as CSV.
- ``POST /data-sources/{id}/customers/build`` creates the churn / 12-month value
  training tables, the "customers now" scoring table and a project with two
  ready pipelines.

Only file data sources (uploaded or imported) are accepted; import a database
table as a file first.
"""

from __future__ import annotations

import io
import uuid
from typing import Annotated, Any, Literal

import pandas as pd
from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from pycaret_server.api.data_import import _free_name
from pycaret_server.api.data_sources import (
    _staging_dir,
    csv_convert,
    register_received,
)
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.sample_data import _unique_project_name
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.plans import check_dataset_count
from pycaret_server.config import get_settings
from pycaret_server.customers import service
from pycaret_server.customers.example import example_orders
from pycaret_server.customers.features import FEATURES
from pycaret_server.customers.orders import OrdersError
from pycaret_server.datasources.uploads import (
    delete_upload,
    read_upload_bytes,
    upload_is_shared,
    upload_uri,
)
from pycaret_server.db import (
    Dataset,
    DataSource,
    Experiment,
    PipelineSpec,
    Project,
    ProjectMember,
    Workspace,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["customers"])


class ColumnMapping(BaseModel):
    """Which column of the orders table is what. Leave empty to detect by name."""

    customer: str | None = Field(default=None, max_length=200)
    date: str | None = Field(default=None, max_length=200)
    amount: str | None = Field(default=None, max_length=200)
    order_id: str | None = Field(default=None, max_length=200)
    product: str | None = Field(default=None, max_length=200)
    channel: str | None = Field(default=None, max_length=200)


class AnalyzeBody(BaseModel):
    mapping: ColumnMapping | None = None
    churn_days: int = Field(default=service.DEFAULT_CHURN_DAYS, description="Days without an order that count as lost (30-365).")
    value_days: int = Field(default=service.DEFAULT_VALUE_DAYS, description="Days ahead the value estimate covers (30-730).")


class ExportBody(AnalyzeBody):
    kind: Literal["segments", "watch_list"] = "segments"


class BuildBody(AnalyzeBody):
    project_name: str | None = Field(default=None, max_length=200)
    lang: Literal["en", "es"] = "en"


def _err(exc: OrdersError) -> ApiError:
    code = exc.code
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, exc.message, **exc.params)


def _load_source(db: Session, user: Any, data_source_id: str, *, write: bool) -> DataSource:
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    if write:
        require_workspace_writer(user, db, ds.workspace_id)
    else:
        _require_access(user, db, ds.workspace_id)
    if ds.kind != "csv_upload":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "customers_source_unsupported",
            "Only uploaded or imported files can be analysed. Import this data as a file first.",
        )
    return ds


def _read_frame(db: Session, ds: DataSource, max_rows: int) -> pd.DataFrame:
    try:
        blob = read_upload_bytes(ds.config or {}, workspace_id=ds.workspace_id, db=db)
        return pd.read_csv(io.BytesIO(blob), nrows=max_rows + 1)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "could_not_read_the_uploaded_csv_check",
            "could not read the uploaded CSV; check the file or upload it again",
        ) from exc


def _analyse(db: Session, ds: DataSource, body: AnalyzeBody) -> service.Analysis:
    s = get_settings()
    df = _read_frame(db, ds, s.customers_max_rows)
    given = body.mapping.model_dump() if body.mapping else None
    try:
        return service.analyse(
            df,
            given,
            churn_days=body.churn_days,
            value_days=body.value_days,
            max_rows=s.customers_max_rows,
            max_customers=s.customers_max_customers,
        )
    except OrdersError as exc:
        raise _err(exc) from exc


@router.post(
    "/workspaces/{workspace_id}/customers/example",
    status_code=status.HTTP_201_CREATED,
    summary="Create an example orders dataset",
)
async def create_example(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """A small online shop (about 1,500 customers, two years) to try the customer pack."""
    s = get_settings()
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    require_workspace_writer(user, db, workspace_id)
    enforce_limit(
        request, "data-create", str(user.id), s.rate_limit_data_create_user, s.rate_limit_data_create_window_seconds
    )
    check_dataset_count(db, workspace_id)
    name = _free_name(db, workspace_id, "Example orders")
    file_id = str(uuid.uuid4())
    with _staging_dir() as staging:
        received = staging / f"{file_id}.source.csv"

        def write() -> int:
            example_orders().to_csv(received, index=False, encoding="utf-8")
            return received.stat().st_size

        total = await run_in_threadpool(write)
        return await register_received(
            workspace_id=workspace_id,
            user=user,
            db=db,
            staging=staging,
            received=received,
            total=total,
            file_id=file_id,
            name=name,
            description="Example orders of an online shop (generated).",
            source_format="sample",
            source_filename="example-orders.csv",
            convert=csv_convert,
            extra_config={"source": "customers_example"},
        )


@router.post(
    "/data-sources/{data_source_id}/customers/analyze",
    summary="Analyse customers from an orders table",
)
def analyze(
    data_source_id: str,
    body: AnalyzeBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Key numbers, RFM segments, ABC classes, cohorts and an overdue watch list.

    Columns are detected by name unless ``mapping`` is given. Findings carry a
    ``code``, a ``severity`` (``info``, ``warning``, ``blocker``) and ``params``.
    """
    s = get_settings()
    ds = _load_source(db, user, data_source_id, write=False)
    enforce_limit(
        request, "customers-analyze", str(user.id), s.rate_limit_customers_analyze, s.rate_limit_customers_window_seconds
    )
    return _analyse(db, ds, body).result


@router.post(
    "/data-sources/{data_source_id}/customers/export",
    summary="Download customers with segment and class as CSV",
)
def export(
    data_source_id: str,
    body: ExportBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    s = get_settings()
    ds = _load_source(db, user, data_source_id, write=False)
    enforce_limit(
        request, "customers-analyze", str(user.id), s.rate_limit_customers_analyze, s.rate_limit_customers_window_seconds
    )
    a = _analyse(db, ds, body)
    text = service.segments_csv(a.summary, watch_only=body.kind == "watch_list")
    fname = "customers-watch-list.csv" if body.kind == "watch_list" else "customers-segments.csv"
    return Response(
        content=text.encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"', "Cache-Control": "no-store"},
    )


_TEXT = {
    "en": {
        "project": "Customers: {name}",
        "churn": "Churn risk",
        "value": "Next-{days}-day value",
        "churn_ds": "{name} - churn training",
        "value_ds": "{name} - value training",
        "now_ds": "{name} - customers now",
        "desc": "Built from the orders in {name}: features as of {cutoff}, results looked at over the following days.",
    },
    "es": {
        "project": "Clientes: {name}",
        "churn": "Riesgo de abandono",
        "value": "Valor a {days} dias",
        "churn_ds": "{name} - entrenamiento abandono",
        "value_ds": "{name} - entrenamiento valor",
        "now_ds": "{name} - clientes hoy",
        "desc": "Creado a partir de los pedidos de {name}: datos hasta {cutoff}, resultado observado en los dias siguientes.",
    },
}


def _step(step_id: str, kind: str, columns: list[str], **params: Any) -> dict[str, Any]:
    return {"id": step_id, "type": kind, "columns": columns, "params": params, "enabled": True}


def _steps() -> list[dict[str, Any]]:
    nums = [c for c in FEATURES if c != "main_channel"]
    return [
        _step("drop-ids", "drop_columns", ["customer_id"]),
        _step("fill-num", "imputation", ["avg_gap_days", "lapse_ratio", "active_months", "distinct_products"], strategy="median"),
        _step("one-hot", "one_hot_encoding", ["main_channel"]),
        _step("scale", "standard_scaler", nums),
    ]


async def _register(
    db: Session,
    user: Any,
    ws_id: str,
    frame: pd.DataFrame,
    name: str,
    description: str,
    created_ids: list[str],
) -> DataSource:
    file_id = str(uuid.uuid4())
    with _staging_dir() as staging:
        received = staging / f"{file_id}.source.csv"

        def write() -> int:
            frame.to_csv(received, index=False, encoding="utf-8")
            return received.stat().st_size

        total = await run_in_threadpool(write)
        check_dataset_count(db, ws_id)
        created = await register_received(
            workspace_id=ws_id,
            user=user,
            db=db,
            staging=staging,
            received=received,
            total=total,
            file_id=file_id,
            name=_free_name(db, ws_id, name),
            description=description,
            source_format="customers",
            source_filename=f"{file_id}.csv",
            convert=csv_convert,
            extra_config={"source": "customers_pack"},
        )
    created_ids.append(created["id"])
    return db.get(DataSource, created["id"])  # type: ignore[return-value]


def _discard(db: Session, ids: list[str]) -> None:
    """Remove datasets created by a build that failed midway (row and stored file)."""
    for ds_id in ids:
        try:
            row = db.get(DataSource, ds_id)
            if row is None:
                continue
            if not upload_is_shared(
                db, upload_uri(row.config), workspace_id=row.workspace_id, exclude_data_source_ids=[row.id]
            ):
                delete_upload(row.config, workspace_id=row.workspace_id, db=db)
            db.delete(row)
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()


@router.post(
    "/data-sources/{data_source_id}/customers/build",
    status_code=status.HTTP_201_CREATED,
    summary="Build customer tables and two ready pipelines",
)
async def build(
    data_source_id: str,
    body: BuildBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Create the churn and value training tables, the scoring table and a project.

    Features use only orders up to a cut-off date; labels use the days after it,
    so a model never sees the future. Refused (422) when the history is shorter
    than 60 days or fewer than 50 customers ordered before the cut-off.
    """
    s = get_settings()
    ds = _load_source(db, user, data_source_id, write=True)
    enforce_limit(
        request, "customers-build", str(user.id), s.rate_limit_customers_build, s.rate_limit_customers_window_seconds
    )
    from pycaret_server.billing.account_limits import check_project_create

    check_project_create(db, ds.workspace_id)
    # Three datasets and a project or nothing: refuse before creating the first one.
    check_dataset_count(db, ds.workspace_id, adding=3)

    def compute() -> dict[str, Any]:
        a = _analyse(db, ds, body)
        try:
            return service.training_tables(a)
        except OrdersError as exc:
            raise _err(exc) from exc

    tables = await run_in_threadpool(compute)
    created_ids: list[str] = []
    try:
        text = _TEXT[body.lang]
        desc = text["desc"].format(name=ds.name, cutoff=tables["cutoff"])
        churn_ds = await _register(db, user, ds.workspace_id, tables["churn"], text["churn_ds"].format(name=ds.name), desc, created_ids)
        value_ds = await _register(db, user, ds.workspace_id, tables["value"], text["value_ds"].format(name=ds.name), desc, created_ids)
        now_ds = await _register(db, user, ds.workspace_id, tables["scoring"], text["now_ds"].format(name=ds.name), desc, created_ids)

        def dataset_row(src: DataSource) -> Dataset:
            cfg = src.config or {}
            row = Dataset(
                workspace_id=src.workspace_id,
                data_source_id=src.id,
                version=1,
                name=src.name,
                schema_json={"columns": [{"name": c} for c in cfg.get("columns") or []], "sample_rows": []},
                row_count=cfg.get("rows"),
                byte_count=cfg.get("size_bytes"),
                created_by=user.id,
            )
            db.add(row)
            return row

        churn_row, value_row, _now_row = dataset_row(churn_ds), dataset_row(value_ds), dataset_row(now_ds)
        project = Project(
            workspace_id=ds.workspace_id,
            name=_unique_project_name(db, ds.workspace_id, text["project"].format(name=ds.name)[:180]),
            description=desc,
            created_by=user.id,
        )
        db.add(project)
        db.flush()
        db.add(ProjectMember(project_id=project.id, user_id=user.id, role="owner"))
        specs: dict[str, str] = {}
        for key, row, task, target, algos, metric in (
            ("churn", churn_row, "classification", "churned", ("lr", "rf", "gbc"), "AUC"),
            ("value", value_row, "regression", "value_next", ("lr", "rf", "gbr"), "MAE"),
        ):
            name = text[key].format(days=tables["value_days"])
            exp = Experiment(
                project_id=project.id,
                name=f"pipeline-studio:{name}",
                task=task,
                target=target,
                setup_params={},
                created_by=user.id,
            )
            db.add(exp)
            db.flush()
            spec = PipelineSpec(
                experiment_id=exp.id,
                dataset_id=row.id,
                name=name,
                family_id=str(uuid.uuid4()),
                version=1,
                steps_json=_steps(),
                model_selection_json={
                    "models": [{"id": m, "mode": "auto", "params": {}} for m in algos],
                    "validation": {"fold": 5},
                    "sort": metric,
                },
                created_by=user.id,
            )
            db.add(spec)
            db.flush()
            specs[key] = spec.id
        db.commit()
    except BaseException:
        db.rollback()
        _discard(db, created_ids)
        raise
    return {
        "project_id": project.id,
        "churn_pipeline_spec_id": specs["churn"],
        "value_pipeline_spec_id": specs["value"],
        "churn_data_source_id": churn_ds.id,
        "value_data_source_id": value_ds.id,
        "scoring_data_source_id": now_ds.id,
        "cutoff": tables["cutoff"],
        "churn_days": tables["churn_days"],
        "value_days": tables["value_days"],
        "churn_rate": tables["churn_rate"],
        "training_rows": int(len(tables["churn"])),
        "scoring_rows": int(len(tables["scoring"])),
    }
