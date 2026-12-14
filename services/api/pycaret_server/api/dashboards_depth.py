"""Dashboards, depth: schema, maps, templates, drill-through rows and PNG / PDF export.

Routes (all under ``/api/v1``, tag ``dashboards``):

- ``GET  /dashboard-schema``                                  kinds, themes, formats, calculation functions, limits.
- ``GET  /dashboard-maps/{region}``                           bundled choropleth geometry (``world``, ``us``).
- ``GET  /workspaces/{id}/dashboard-templates``               built-in and saved templates.
- ``POST /workspaces/{id}/dashboard-templates``               keep a dashboard as a template.
- ``DELETE /workspaces/{id}/dashboard-templates/{tid}``       remove a saved template.
- ``POST /workspaces/{id}/dashboards/from-template``          a new dashboard from a template and a data source.
- ``POST /dashboards/{id}/panels/{panel}/rows``               the rows behind a panel (drill-through), same filters.
- ``POST /dashboards/{id}/export``                            a PNG or PDF of the dashboard as it is now.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server import bi_security
from pycaret_server.api import ask_data as ask_api
from pycaret_server.api.dashboards import (
    _get,
    _read,
    _request_filters,
    _spec_of,
    _validated,
)
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.ask_data import dsl
from pycaret_server.audit import record_event
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.dashboards import export, geo, limits, themes
from pycaret_server.dashboards import render as renderer
from pycaret_server.dashboards import service, templates
from pycaret_server.dashboards import spec as specmod
from pycaret_server.dashboards.models import DashboardTemplate
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm.language import request_language
from pycaret_server.metrics import service as metric_service
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.semantic import formula as semantic_formula

router = APIRouter(tags=["dashboards"])
ROW_COLUMNS = 14
ROW_LIMIT = 100


class TemplateSave(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=300)
    dashboard_id: str


class FromTemplate(BaseModel):
    template_id: str = Field(description="A built-in id (sales-overview...) or a saved template id.")
    data_source_id: str
    mapping: dict[str, str] = Field(default_factory=dict, description="Slot key to the column that fills it.")
    title: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=300)


class RowsBody(BaseModel):
    filters: dict[str, Any] | None = Field(
        default=None, description="Same shape as the render ``filters`` (date, values, cross)."
    )
    select: dict[str, list[str]] | None = Field(
        default=None, description='The clicked mark: {"<column>": ["<value>"]}. At most 2 columns.'
    )
    limit: int = Field(default=ROW_LIMIT, ge=1, le=200)


class ExportBody(BaseModel):
    format: str = Field(default="png", pattern="^(png|pdf)$")
    filters: dict[str, Any] | None = None
    version: int | None = Field(default=None, ge=1)
    lang: str | None = Field(default=None, pattern="^(en|es)$")


# ------------------------------------------------------------------ schema, maps


@router.get("/dashboard-schema", summary="What a dashboard may contain")
def dashboard_schema(user: CurrentUser) -> dict[str, Any]:
    """Panel kinds, themes, conditional-format operators, calculation functions, map regions and the caps."""
    s = get_settings()
    return {
        "kinds": list(specmod.KINDS),
        "grouped_kinds": list(specmod.GROUPED_KINDS),
        "single_kinds": list(specmod.SINGLE_KINDS),
        "themes": themes.catalog(),
        "tones": {k: v for k, v in themes.TONE_COLORS.items()},
        "format_ops": list(specmod.FORMAT_OPS),
        "map_regions": list(geo.REGIONS),
        "calc_functions": sorted(semantic_formula.PLAIN_FUNCS),
        "calc_units": list(specmod.CALC_UNITS),
        "clicks": list(specmod.CLICKS),
        "drill_targets": list(specmod.DRILL_TARGETS),
        "export_formats": sorted(export.FORMATS),
        "limits": {
            "panels": specmod.MAX_PANELS,
            "filters": specmod.MAX_FILTERS,
            "calculations": specmod.MAX_CALCULATIONS,
            "format_rules": specmod.MAX_FORMAT_RULES,
            "panel_rows": s.dashboard_panel_max_rows,
            "stale_hours": specmod.MAX_STALE_HOURS,
        },
    }


@router.get("/dashboard-maps/{region}", summary="Bundled map geometry")
def dashboard_map(region: str, user: CurrentUser) -> Response:
    """Regions as projected SVG paths (Natural Earth, public domain). Static: cached by the browser."""
    import json

    if region not in geo.REGIONS:
        raise ApiError(status.HTTP_404_NOT_FOUND, "dashboard_map_not_found", "map not found")
    return Response(
        json.dumps(geo.load(region), separators=(",", ":")),
        media_type="application/json",
        headers={"Cache-Control": "private, max-age=86400"},
    )


# ------------------------------------------------------------------ templates


def _template_item(t: DashboardTemplate) -> dict[str, Any]:
    return {
        "id": t.id,
        "builtin": False,
        "name": {"en": t.name, "es": t.name},
        "description": {"en": t.description or "", "es": t.description or ""},
        "slots": [],
        "panels": len((t.spec or {}).get("panels", [])),
    }


@router.get("/workspaces/{workspace_id}/dashboard-templates", summary="Dashboard templates")
def list_templates(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    mine = db.scalars(
        select(DashboardTemplate).where(DashboardTemplate.workspace_id == workspace_id).order_by(DashboardTemplate.name)
    ).all()
    from pycaret_server.billing import plans

    _plan, lim = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return {
        "items": [templates.catalog_item(t) for t in templates.BUILTIN] + [_template_item(t) for t in mine],
        "max_templates": None if lim is None else lim.max_dashboard_templates,
    }


@router.post(
    "/workspaces/{workspace_id}/dashboard-templates",
    status_code=status.HTTP_201_CREATED,
    summary="Keep a dashboard as a template",
)
def save_template(
    workspace_id: str,
    body: TemplateSave,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The data source becomes a placeholder: pick another data source (with the same columns) when you use it."""
    require_workspace_writer(user, db, workspace_id)
    d = _get(db, body.dashboard_id)
    if d.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "dashboard_not_found", "dashboard not found")
    limits.check_template_quota(db, workspace_id)
    _n, spec = _spec_of(db, d, None)
    ds_ids = {p["data_source_id"] for p in spec["panels"] if p.get("data_source_id")}
    t = DashboardTemplate(
        workspace_id=workspace_id,
        name=body.name.strip(),
        description=(body.description or "").strip() or None,
        spec=templates.templatise(spec, ds_ids),
        created_by=user.id,
    )
    db.add(t)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT, "dashboard_template_name_taken", "a template with this name already exists"
        ) from exc
    record_event(
        db, "dashboards.template_create", request=request, user_id=user.id, workspace_id=workspace_id,
        target_type="dashboard", target_id=d.id, payload={"template_id": t.id},
    )
    db.commit()
    return _template_item(t)


@router.delete(
    "/workspaces/{workspace_id}/dashboard-templates/{template_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a saved template",
)
def delete_template(
    workspace_id: str,
    template_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    require_workspace_writer(user, db, workspace_id)
    t = db.get(DashboardTemplate, template_id)
    if t is None or t.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "dashboard_template_not_found", "template not found")
    db.delete(t)
    record_event(
        db, "dashboards.template_delete", request=request, user_id=user.id, workspace_id=workspace_id,
        target_type="dashboard_template", target_id=template_id,
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/workspaces/{workspace_id}/dashboards/from-template",
    status_code=status.HTTP_201_CREATED,
    summary="Create a dashboard from a template",
)
def from_template(
    workspace_id: str,
    body: FromTemplate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    from pycaret_server.dashboards import limits as dash_limits

    require_workspace_writer(user, db, workspace_id)
    dash_limits.check_dashboard_quota(db, workspace_id)
    ds = ask_api._data_source(db, user, body.data_source_id)  # noqa: SLF001
    if ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    built = templates.builtin(body.template_id)
    if built is not None:
        slots, tspec = built["slots"], built["spec"]
    else:
        saved = db.get(DashboardTemplate, body.template_id)
        if saved is None or saved.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "dashboard_template_not_found", "template not found")
        slots, tspec = [], saved.spec
    facts = ask_api._schema(ds, user, db, ask_api._viewer(db, user, ds))  # noqa: SLF001
    templates.check_mapping(slots, body.mapping, facts["columns"])
    raw = templates.instantiate(tspec, ds.id, body.mapping, body.title)
    spec = _validated(db, user, workspace_id, raw)
    d = service.create(db, workspace_id, user.id, spec, body.note)
    record_event(
        db, "dashboards.create", request=request, user_id=user.id, workspace_id=workspace_id,
        target_type="dashboard", target_id=d.id, payload={"panels": len(spec["panels"]), "template": body.template_id[:36]},
    )
    db.commit()
    return service.serialise(db, d, spec=spec, detail=True)


# ------------------------------------------------------------------ drill-through rows


@router.post("/dashboards/{dashboard_id}/panels/{panel_id}/rows", summary="Rows behind a panel")
def panel_rows(
    dashboard_id: str,
    panel_id: str,
    body: RowsBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Drill-through: the source rows of a metric or plan panel, with the dashboard's filters and the clicked mark applied.

    Row security applies like everywhere else. Panels over saved queries, semantic models, pivots or deployment KPIs
    have no source rows to show (``dashboard_rows_unsupported``).
    """
    d = _read(db, user, dashboard_id)
    enforce_limit(
        request, "dashboard_render", str(user.id),
        get_settings().rate_limit_dashboard_render_user, get_settings().rate_limit_dashboard_render_window_seconds,
    )
    _n, spec = _spec_of(db, d, None)
    panel = next((p for p in spec["panels"] if p["id"] == panel_id), None)
    if panel is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "dashboard_panel_not_found", "panel not found")
    if panel["kind"] == "text" or "metric" not in panel and "plan" not in panel:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "dashboard_rows_unsupported",
            "this panel has no source rows to show",
        )
    import json

    filters = _request_filters(spec, json.dumps(body.filters) if body.filters else None)
    eff = renderer.effective_filters(spec, filters)
    selected = body.select or {}
    if len(selected) > 2 or any(not v or len(v) > 20 for v in selected.values()):
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "dashboard_filters_invalid", "the selection is not valid", field="select")
    ds = ask_api._data_source(db, user, panel["data_source_id"])  # noqa: SLF001
    if ds.workspace_id != d.workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    with ask_api._slot():  # noqa: SLF001
        prepared = ask_api._prepare(ds, user, db, bi_security.viewer_for(db, user, d.workspace_id))  # noqa: SLF001
        catalog = metric_service.load_catalog(db, d.workspace_id, ds.id)
        kinds = {c.name: c.kind for c in prepared.columns}
        resolved = catalog.get(panel.get("metric", "")) if "metric" in panel else None
        metric_time = (resolved.spec or {}).get("time_column") if resolved is not None else None
        extra, _skipped = renderer.panel_filters(panel, spec, eff, kinds, metric_time, datetime.now(UTC).date())
        base = list((panel.get("plan") or {}).get("filters") or []) if "plan" in panel else list((resolved.spec or {}).get("filters") or [])
        for col, vals in selected.items():
            if kinds.get(col) != "categorical":
                raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "dashboard_filters_invalid", "the selection is not valid", field="select")
            extra.append({"column": col, "op": "in", "value": vals})
        names = [c.name for c in prepared.columns][:ROW_COLUMNS]
        raw = {"select": names, "filters": base + extra, "limit": min(body.limit, 200)}
        try:
            plan = dsl.validate_plan(raw, prepared.columns, {k: v.name for k, v in catalog.items()})
        except dsl.PlanError as exc:
            raise ask_api._plan_api_error(exc) from exc  # noqa: SLF001
        limits_ = ask_api._limits(user)  # noqa: SLF001
        limits_.max_result_rows = 200
        result = renderer._execute(prepared, plan, limits_, catalog)  # noqa: SLF001
    return {
        "columns": result["columns"],
        "kinds": result["kinds"],
        "rows": result["rows"],
        "matched_rows": result["matched_rows"],
        "truncated": result["matched_rows"] > len(result["rows"]),
    }


# ------------------------------------------------------------------ export


@router.post("/dashboards/{dashboard_id}/export", summary="Export a dashboard as PNG or PDF")
def export_dashboard(
    dashboard_id: str,
    body: ExportBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """The dashboard computed now (with ``filters``) and drawn by a bounded child process; counts against the daily cap."""
    d = _read(db, user, dashboard_id)
    s = get_settings()
    enforce_limit(
        request, "dashboard_export", str(user.id), s.rate_limit_dashboard_export_user,
        s.rate_limit_dashboard_export_window_seconds,
    )
    limits.check_export_quota(db, d.workspace_id)
    import json

    number, spec = _spec_of(db, d, body.version)
    filters = _request_filters(spec, json.dumps(body.filters) if body.filters else None)
    rendered = renderer.render(db, user, d.workspace_id, spec, filters)
    payload = service.public_payload(spec, rendered)
    payload["lang"] = body.lang or request_language(request)
    data = export.draw(payload, body.format)
    record_event(
        db, "dashboards.export", request=request, user_id=user.id, workspace_id=d.workspace_id,
        target_type="dashboard", target_id=d.id, payload={"format": body.format, "version": number},
    )
    db.commit()
    from pycaret_server.analyst_reports import render as report_render

    name = report_render.slug(d.name) or "dashboard"
    return Response(
        data,
        media_type=export.FORMATS[body.format],
        headers={"Content-Disposition": f'attachment; filename="{name}.{body.format}"', "Cache-Control": "no-store"},
    )
