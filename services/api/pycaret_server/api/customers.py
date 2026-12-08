"""Customer pack: analytics and prediction tables from an orders table.

- ``POST /workspaces/{ws}/customers/example`` creates an example orders dataset.
- ``POST /data-sources/{id}/customers/analyze`` key numbers, RFM segments, ABC,
  cohorts and an overdue watch list (no model is trained).
- ``POST /data-sources/{id}/customers/export`` the same, per customer, as CSV.
- ``POST /data-sources/{id}/customers/build`` creates the churn / 12-month value
  training tables, the "customers now" scoring table and a project with two
  ready pipelines.

Any CSV file, link, database table or store connection (Shopify, WooCommerce) can be
the orders table. The built tables are a *recipe* on it (``config.customers_recipe``): when
the orders refresh they are made again, so the weekly list follows the new orders.
"""

from __future__ import annotations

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
from pycaret_server.customers import source as orders_source
from pycaret_server.customers.example import example_orders
from pycaret_server.customers.features import FEATURES
from pycaret_server.customers.orders import OrdersError
from pycaret_server.datasources.uploads import (
    UPLOAD_KINDS,
    delete_upload,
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
    email: str | None = Field(default=None, max_length=200, description="E-mail: identifies guest checkouts.")
    status: str | None = Field(
        default=None, max_length=200, description="Order status or cancelled date: cancelled, pending and test orders are left out."
    )
    test: str | None = Field(default=None, max_length=200, description="Yes/no test-order flag.")
    refund: str | None = Field(default=None, max_length=200, description="Amount refunded on the order (subtracted).")
    tax: str | None = Field(default=None, max_length=200, description="Tax (subtracted from a gross total).")
    shipping: str | None = Field(default=None, max_length=200, description="Shipping (subtracted from a gross total).")
    cost: str | None = Field(default=None, max_length=200, description="Cost of goods: value is margin, not revenue.")
    currency: str | None = Field(default=None, max_length=200, description="Currency: one currency per analysis.")


class AnalyzeBody(BaseModel):
    mapping: ColumnMapping | None = Field(
        default=None, description="Roles left out are detected by column name; null means unused."
    )
    churn_days: int | None = Field(
        default=None,
        description=(
            "Store inactivity window in days (30-365), used for one-time buyers (and for everybody "
            "with churn_mode=fixed). Leave empty to derive it from the orders: the days within "
            "which 8 in 10 returning customers order again (90 when there are too few)."
        ),
    )
    churn_mode: Literal["rhythm", "fixed"] = Field(
        default="rhythm",
        description="rhythm: a repeat customer is lost after twice their own usual gap; fixed: the store window for all.",
    )
    value_days: int = Field(default=service.DEFAULT_VALUE_DAYS, description="Days ahead the value estimate covers (30-730).")
    prices_include_tax: bool = Field(
        default=False,
        description=(
            "Uploaded files only: the amounts include VAT. The tax column is subtracted when it is "
            "chosen, otherwise the amount is divided by 1 + vat_rate / 100. Store connections "
            "already give net sales."
        ),
    )
    vat_rate: float | None = Field(
        default=None,
        gt=0,
        le=100,
        description="VAT rate in percent (for example 21) used when prices include tax and no tax column is chosen.",
    )


class ExportBody(AnalyzeBody):
    kind: Literal["segments", "watch_list"] = "segments"
    control_percent: int = Field(
        default=0,
        ge=0,
        le=service.MAX_CONTROL_PERCENT,
        description=(
            "Keep this share of customers (0-50 %) as a control group: a `group` column says "
            "contact or control, the same customers every time, and the same ones the models "
            "built from these orders hold out in their lists. The app suggests 10 for the "
            "overdue list. Compare them after the campaign. People on the workspace's opt-out "
            "list are left out of the file."
        ),
    )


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
    orders_source.check_source(ds)
    return ds


def _analyse(db: Session, ds: DataSource, body: AnalyzeBody, user_id: str | None = None) -> service.Analysis:
    s = get_settings()
    if body.prices_include_tax and ds.kind not in UPLOAD_KINDS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "customers_tax_option_upload_only",
            "prices including tax is an option for uploaded files; a store connection already gives net sales",
        )
    df = orders_source.read_orders(db, ds, s.customers_max_rows, user_id)
    given = body.mapping.model_dump(exclude_unset=True) if body.mapping else None
    try:
        return service.analyse(
            df,
            given,
            churn_days=body.churn_days,
            value_days=body.value_days,
            churn_mode=body.churn_mode,
            max_rows=s.customers_max_rows,
            max_customers=s.customers_max_customers,
            prices_include_tax=body.prices_include_tax,
            vat_rate=body.vat_rate if body.prices_include_tax else None,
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
    return _analyse(db, ds, body, str(user.id)).result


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
    a = _analyse(db, ds, body, str(user.id))
    frame = service.segments_frame(
        a.summary, watch_only=body.kind == "watch_list", control_percent=body.control_percent, salt=ds.id
    )
    # People who objected to marketing profiling (the workspace's opt-out list) are left out.
    from pycaret_server.compliance import suppression

    frame, _n_opted_out = suppression.filter_frame(
        db, ds.workspace_id, frame, source="customers", columns=["customer_id"]
    )
    text = service.frame_csv(frame)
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
        "value": "Next-{days}-day spend (net revenue)",
        "margin": "Next-{days}-day margin",
        "churn_ds": "{name} - churn training",
        "value_ds": "{name} - value training",
        "now_ds": "{name} - customers now",
        "desc": "Made from the orders in {name} (data up to {until}); remade when those orders refresh. Training uses active customers at {cuts} cut-off dates.",
    },
    "es": {
        "project": "Clientes: {name}",
        "churn": "Riesgo de abandono",
        "value": "Gasto a {days} dias (ingresos netos)",
        "margin": "Margen a {days} dias",
        "churn_ds": "{name} - entrenamiento abandono",
        "value_ds": "{name} - entrenamiento valor",
        "now_ds": "{name} - clientes hoy",
        "desc": "Hecho con los pedidos de {name} (datos hasta {until}); se rehace cuando esos pedidos se actualizan. El entrenamiento usa los clientes activos en {cuts} fechas de corte.",
    },
}


def _step(step_id: str, kind: str, columns: list[str], **params: Any) -> dict[str, Any]:
    return {"id": step_id, "type": kind, "columns": columns, "params": params, "enabled": True}


def _steps() -> list[dict[str, Any]]:
    # ``customer_id`` is the cross-validation group (one customer never sits in two folds, as
    # the stacked cut-offs repeat customers) and is kept out of the features by the engine.
    nums = [c for c in FEATURES if c != "main_channel"]
    return [
        _step("drop-ids", "drop_columns", ["snapshot_date"]),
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
    recipe: dict[str, Any],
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
            extra_config={"source": "customers_pack", "customers_recipe": recipe},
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

    def compute() -> tuple[service.Analysis, dict[str, Any]]:
        a = _analyse(db, ds, body, str(user.id))
        try:
            return a, service.training_tables(a)
        except OrdersError as exc:
            raise _err(exc) from exc

    a, tables = await run_in_threadpool(compute)
    from pycaret_server.data_refresh import _row_multiset_hash, refreshable

    created_ids: list[str] = []
    try:
        text = _TEXT[body.lang]
        desc = text["desc"].format(name=ds.name, until=tables["data_until"], cuts=len(tables["cutoffs"]))
        frames: dict[str, pd.DataFrame] = {}
        sources: dict[str, DataSource] = {}
        for role, key in (("churn", "churn_ds"), ("value", "value_ds"), ("scoring", "now_ds")):
            frames[role] = tables[role]
            sources[role] = await _register(
                db,
                user,
                ds.workspace_id,
                tables[role],
                text[key].format(name=ds.name),
                desc,
                created_ids,
                service.recipe_of(a, body.churn_days, role, ds.id),
            )
        churn_ds, value_ds, now_ds = sources["churn"], sources["value"], sources["scoring"]

        def dataset_row(src: DataSource, frame: pd.DataFrame) -> Dataset:
            cfg = src.config or {}
            row = Dataset(
                workspace_id=src.workspace_id,
                data_source_id=src.id,
                version=1,
                name=src.name,
                schema_json={"columns": [{"name": c} for c in cfg.get("columns") or []], "sample_rows": []},
                row_count=cfg.get("rows"),
                byte_count=cfg.get("size_bytes"),
                # Same content hash a refresh computes, so unchanged orders make no new version.
                content_hash=_row_multiset_hash(frame),
                created_by=user.id,
            )
            db.add(row)
            return row

        churn_row = dataset_row(churn_ds, frames["churn"])
        value_row = dataset_row(value_ds, frames["value"])
        dataset_row(now_ds, frames["scoring"])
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
        # Value is ranked by R2 (squared error): with most customers spending 0 next year,
        # MAE rewards predicting about 0 for everybody (the median) and loses the ranking.
        value_name = "margin" if tables["value_target"] == "margin_next" else "value"
        for key, row, task, target, algos, metric, strategy in (
            ("churn", churn_row, "classification", "churned", ("lr", "rf", "gbc"), "AUC", "stratifiedgroupkfold"),
            ("value", value_row, "regression", tables["value_target"], ("lr", "rf", "gbr"), "R2", "groupkfold"),
        ):
            name = text[value_name if key == "value" else key].format(days=tables["value_days"])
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
                    "validation": {"fold": 5, "fold_strategy": strategy, "fold_groups": "customer_id"},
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
        "cutoffs": tables["cutoffs"],
        "data_until": tables["data_until"],
        "churn_days": tables["churn_days"],
        "churn_mode": tables["churn_mode"],
        "value_days": tables["value_days"],
        "value_target": tables["value_target"],
        "churn_rate": tables["churn_rate"],
        "training_rows": int(len(tables["churn"])),
        "scoring_rows": int(len(tables["scoring"])),
        "inactive_not_scored": tables["inactive_not_scored"],
        # Small data still builds; the value estimate is flagged as rough.
        "value_warnings": a.result["value_warnings"],
        # The orders can pull new data, so the tables follow them (a plain upload cannot).
        "auto_refresh": refreshable(ds)[0],
    }
