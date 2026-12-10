"""AutoDoc: technical documentation of a trained model, and the workspace's template for it.

- ``GET /runs/{run_id}/trials/{trial_id}/autodoc?format=html|pdf|docx&lang=en|es`` (viewer)
- ``GET /workspaces/{id}/autodoc-template`` (member)
- ``PUT /workspaces/{id}/autodoc-template`` (workspace admin)

The page is built from stored data with fixed templates (``pycaret_server.autodoc``);
gathering the model-based facts is bounded by ``model_report_timeout_seconds``.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from pycaret_server.api.runs import _trial_access
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.autodoc import content, render, template as tpl
from pycaret_server.config import get_settings
from pycaret_server.db import Workspace, get_db
from pycaret_server.errors import ApiError
from pycaret_server.model_report import facts as report_facts
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["automl"])

MAX_AUTODOC_BYTES = 4_000_000
_MEDIA = {
    "html": "text/html; charset=utf-8",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _workspace(db: Session, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(404, "workspace_not_found", "workspace not found")
    return ws


@router.get("/workspaces/{workspace_id}/autodoc-template", summary="The AutoDoc template")
def get_template(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    out = tpl.public(tpl.stored(_workspace(db, workspace_id).config))
    out["available_sections"] = list(tpl.SECTIONS)
    return out


@router.put("/workspaces/{workspace_id}/autodoc-template", summary="Save the AutoDoc template")
def put_template(
    workspace_id: str,
    body: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Sections (on/off and order), title, header and footer text, and a PNG logo.

    ``logo_png_b64``: omit to keep the logo, ``""`` to remove it.
    """
    _require_admin(user, db, workspace_id)
    ws = _workspace(db, workspace_id)
    new = tpl.normalise(body, tpl.stored(ws.config))
    ws.config = {**(ws.config or {}), "autodoc": new}
    db.commit()
    out = tpl.public(new)
    out["available_sections"] = list(tpl.SECTIONS)
    return out


@router.get(
    "/runs/{run_id}/trials/{trial_id}/autodoc",
    summary="Technical documentation of a model",
    responses={200: {"content": {"application/pdf": {}, "text/html": {}}}},
)
def trial_autodoc(
    run_id: str,
    trial_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    format: Annotated[str, Query(pattern="^(html|pdf|docx)$")] = "html",  # noqa: A002
    lang: Annotated[str, Query(pattern="^(es|en)$")] = "en",
    download: bool = False,
) -> Response:
    settings = get_settings()
    enforce_limit(
        request,
        "model-report",
        str(getattr(user, "id", "anon")),
        settings.rate_limit_model_report,
        settings.rate_limit_model_report_window_seconds,
    )
    run, trial = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    if trial.status != "succeeded":
        raise ApiError(
            409,
            "trial_not_finished_no_report",
            "the model has not finished training, so there is no report yet",
        )
    facts = report_facts.gather(run, trial, db, timeout=settings.model_report_timeout_seconds)
    snap = run.snapshot or {}
    facts["automl"] = snap.get("automl")
    facts["imbalance"] = snap.get("imbalance")
    facts["run_id"], facts["trial_id"] = run.id, trial.id
    facts["promoted"] = bool(getattr(trial, "fitted_pipeline_id", None))
    from pycaret_server.agency.core import project_of_run

    project = project_of_run(db, run.id)
    ws = db.get(Workspace, project.workspace_id) if project is not None else None
    template = tpl.stored(ws.config if ws is not None else None)
    stored_path = trial.stored_path
    stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in trial.model_id) or "model"
    db.close()

    blueprint = None
    if stored_path:
        try:
            from pycaret_server.api.plots import _load_pipeline_artifact
            from pycaret_server.automl import blueprint as bp

            blueprint = bp.describe(_load_pipeline_artifact(stored_path))
        except Exception:  # noqa: BLE001 - an unreadable pickle just drops the blueprint
            blueprint = None
    doc = content.build(facts, blueprint, lang, settings.app_name, template)
    if format == "html":
        data: bytes = render.to_html(doc, template).encode("utf-8")
    elif format == "pdf":
        data = render.to_pdf(doc, template)
    else:
        data = render.to_docx(doc, template)
    if len(data) > MAX_AUTODOC_BYTES:
        raise ApiError(413, "report_too_large", "the report is too large")
    headers = {"Content-Disposition": f'attachment; filename="{stem}_autodoc_{lang}.{format}"'}
    if format == "html" and not download:
        headers = {"Content-Disposition": "inline"}
    return Response(data, media_type=_MEDIA[format], headers=headers)
