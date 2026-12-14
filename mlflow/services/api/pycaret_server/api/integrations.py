"""Use a deployed model from a spreadsheet: =PREDECIR() in Sheets and Excel.

* ``GET /deployments/{id}/sheets-kit``: the Apps Script prefilled with the
  deployment's address and column order, the Excel add-in manifest URL and the
  formulas to paste.
* ``GET /deployments/{id}/sheet-template``: a CSV or XLSX with the model's
  headers and one example row.
* ``GET /integrations/excel/manifest.xml`` and ``.../assets/{name}``: the Excel
  add-in itself, public (static files, no data). Serving it from the API keeps
  the add-in on the same origin as the model it calls.
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from pycaret_server import integrations as kit
from pycaret_server.api.deployments import (
    _deployment_schema,
    _example_row,
    _get_internal_deployment,
)
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["integrations"])

_PRIVATE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


def _base(request: Request, *, strict: bool = False) -> str:
    """The public address of this server.

    ``strict`` (the add-in manifest and files) refuses to guess it from the
    request's ``Host`` header in production: a manifest built from a spoofed
    host would point Excel at someone else's scripts.
    """
    s = get_settings()
    configured = s.public_url or s.public_base_url
    if strict and not configured and s.environment == "prod":
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "public_address_not_configured_for_the_add_in",
            "the public address of this server is not configured (PYCARET_PUBLIC_URL), "
            "so the Excel add-in cannot be served",
        )
    return (configured or str(request.base_url)).rstrip("/")


def _limit(request: Request, user: CurrentUser, scope: str) -> None:
    """Per-user budget: each call reads the dataset behind the deployment."""
    s = get_settings()
    enforce_limit(
        request,
        scope,
        str(user.id),
        s.rate_limit_sheets_kit,
        s.rate_limit_sheets_kit_window_seconds,
    )


@router.get("/deployments/{deployment_id}/sheets-kit", summary="Everything to call a deployment from Sheets or Excel")
def sheets_kit(
    deployment_id: str,
    request: Request,
    response: Response,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """The Apps Script (Google Sheets), the Excel add-in and the sample sheet.

    The script comes with this deployment's slug, the server address and the
    model's input columns already filled in. Neither the script nor the add-in
    holds a key: users paste a ``predict`` API key in their own sidebar.
    """
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    _limit(request, user, "sheets-kit")
    response.headers.update(_PRIVATE)
    base = _base(request)
    schema = _deployment_schema(db, d) or {}
    columns = [str(c["name"]) for c in schema.get("columns", [])]
    slug = d.endpoint_slug
    last = _col_letter(max(len(columns), 1))
    rng = f"A1:{last}100"
    return {
        "deployment_id": d.id,
        "endpoint_slug": slug,
        "endpoint_url": f"{base}/api/v1/deployments/{slug}/predict",
        "base_url": base,
        "auth_mode": d.auth_mode,
        "needs_key": d.auth_mode != "public",
        "columns": columns,
        "apps_script": kit.sheets_script(base, slug, columns),
        "excel_manifest_url": f"{base}/api/v1/integrations/excel/manifest.xml",
        "formulas": {
            "sheets": f'=PREDECIR("{slug}", {rng})',
            "sheets_prob": f'=PREDECIR_PROB("{slug}", {rng})',
            "excel": f'=MLFLOW.PREDECIR("{slug}", {rng})',
            "excel_prob": f'=MLFLOW.PREDECIR_PROB("{slug}", {rng})',
            # Yes/no of the deployment's action rule (the same cut-off as the API).
            "sheets_decision": f'=PREDECIR_DECISION("{slug}", {rng})',
            "excel_decision": f'=MLFLOW.PREDECIR_DECISION("{slug}", {rng})',
        },
        "limits": {"rows_per_call": 5000, "rows_per_request": 500, "seconds": 30},
    }


def _col_letter(n: int) -> str:
    out = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


@router.get("/deployments/{deployment_id}/sheet-template", summary="Sample sheet with the model's headers")
def sheet_template(
    deployment_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    format: Annotated[str, Query(pattern="^(csv|xlsx)$")] = "xlsx",  # noqa: A002
    lang: Annotated[str, Query(pattern="^(en|es)$")] = "es",
) -> Response:
    """A CSV or XLSX whose first row is the model's input columns, in order."""
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    _limit(request, user, "sheets-template")
    schema = _deployment_schema(db, d)
    columns = [str(c["name"]) for c in (schema or {}).get("columns", [])]
    if not columns:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "model_input_columns_unknown_no_sample_sheet",
            "the input columns of this model are unknown, so no sample sheet can be built",
        )
    example = _example_row(schema)
    stem = re.sub(r"[^a-z0-9-]+", "-", d.endpoint_slug.lower()).strip("-") or "modelo"
    if format == "csv":
        body = kit.template_csv(columns, example)
        media = "text/csv; charset=utf-8"
    else:
        body = kit.template_xlsx(columns, example, d.endpoint_slug, lang)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(
        body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{stem}-plantilla.{format}"', **_PRIVATE},
    )


@router.get("/integrations/excel/manifest.xml", summary="Excel add-in manifest", include_in_schema=True)
def excel_manifest(request: Request) -> Response:
    """The manifest to sideload (or publish) the mymlflow add-in in Excel."""
    return Response(
        kit.excel_manifest(_base(request, strict=True)),
        media_type="application/xml; charset=utf-8",
        headers=kit.asset_headers("manifest.xml"),
    )


@router.get("/integrations/excel/assets/{name}", summary="Excel add-in file")
def excel_asset(name: str, request: Request) -> Response:
    """One file of the Excel add-in (functions, metadata, task pane, icons)."""
    m = re.fullmatch(r"icon-(\d+)\.png", name)
    if m and int(m.group(1)) in kit.ICON_SIZES:
        return Response(
            kit.icon_png(int(m.group(1))),
            media_type="image/png",
            headers={**kit.asset_headers("icon.png"), "Cache-Control": "public, max-age=86400"},
        )
    text = kit.excel_asset(name, _base(request, strict=True))
    if text is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "add_in_file_not_found", "add-in file not found")
    return Response(text, media_type=kit.EXCEL_ASSETS[name], headers=kit.asset_headers(name))
