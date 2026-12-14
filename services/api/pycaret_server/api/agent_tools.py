"""Deployed models as agent tools: what can be called and with which columns.

Routes (``predict`` or ``read`` scope, so a predict-only key handed to an
agent can discover what it may call without reading the rest of the
workspace):

  GET /agent-tools                   active deployments the caller is a member of
  GET /agent-tools/{endpoint_slug}   one of them, with its input columns
  GET /deployments/{endpoint_slug}/tool-manifest
                                     the same deployment as a JSON-schema tool definition
                                     (name, description, input/output schema, how to call it)

Predictions themselves stay on ``POST /deployments/{endpoint_slug}/predict``.
The column description never contains a row of the training data: numbers are
summarised by their median, texts by their categories (only when a column has
few, repeated values) or by a placeholder.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    Deployment,
    Experiment,
    Pipeline,
    Run,
    User,
    WorkspaceMember,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.serving import get_registry

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent-tools", tags=["agent-tools"])
#: ``/deployments/{slug}/tool-manifest`` (same tag; mounted next to ``router``).
manifest_router = APIRouter(tags=["agent-tools"])

#: Rows an agent should send per call (the MCP ``predict`` tool enforces it).
MAX_ROWS = 1000
#: A text column with at most this many distinct values lists them.
MAX_CATEGORIES = 20

ColumnType = Literal["number", "integer", "boolean", "datetime", "string"]


class AgentToolColumn(BaseModel):
    name: str
    type: ColumnType
    required: bool
    #: Known categories of a low-cardinality text column.
    values: list[str] | None = None


class AgentToolSummary(BaseModel):
    slug: str
    deployment_id: str
    workspace_id: str
    title: str
    description: str | None
    task: str | None
    target: str | None
    version: int | None
    auth_mode: str
    max_rows: int = MAX_ROWS


class AgentToolDetail(AgentToolSummary):
    #: ``None`` when the input columns are unknown (the dataset is gone).
    columns: list[AgentToolColumn] | None
    example_request: dict[str, Any] | None


def _run_of(db: Session, pipe: Pipeline | None) -> Run | None:
    return db.get(Run, pipe.origin_run_id) if pipe is not None and pipe.origin_run_id else None


def _summary(db: Session, d: Deployment) -> dict[str, Any]:
    pipe = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
    run = _run_of(db, pipe)
    exp = db.get(Experiment, run.experiment_id) if run is not None else None
    snap = (run.snapshot or {}) if run is not None else {}
    return {
        "slug": d.endpoint_slug,
        "deployment_id": d.id,
        "workspace_id": d.workspace_id,
        "title": pipe.name if pipe is not None else d.endpoint_slug,
        "description": pipe.description if pipe is not None else None,
        "task": exp.task if exp is not None else None,
        "target": snap.get("target") or (exp.target if exp is not None else None),
        "version": pipe.version if pipe is not None else None,
        "auth_mode": d.auth_mode or "workspace",
    }


def _column_type(dtype: str) -> ColumnType:
    d = dtype.lower()
    if d.startswith("bool"):
        return "boolean"
    if d.startswith(("int", "uint")):
        return "integer"
    if d.startswith("float"):
        return "number"
    if d.startswith("datetime"):
        return "datetime"
    return "string"


def _describe_column(series: Any, *, required: bool) -> tuple[dict[str, Any], Any]:
    """``(column description, example value)`` without exposing a data row."""
    kind = _column_type(str(series.dtype))
    column: dict[str, Any] = {"name": str(series.name), "type": kind, "required": required}
    known = series.dropna()
    if kind in ("integer", "number"):
        median = float(known.median()) if len(known) else 0.0
        return column, int(median) if kind == "integer" else round(median, 4)
    if kind == "boolean":
        return column, True
    if kind == "datetime":
        return column, "2026-01-01T00:00:00"
    counts = known.astype(str).value_counts()
    # Categories, not identifiers: few values, each seen several times.
    if 0 < len(counts) <= MAX_CATEGORIES and len(known) >= 5 * len(counts):
        values = [str(v)[:200] for v in counts.index]
        return {**column, "values": values}, values[0]
    return column, "text"


def _columns(
    db: Session, d: Deployment
) -> tuple[list[dict[str, Any]] | None, dict[str, Any] | None]:
    pipe = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
    run = _run_of(db, pipe)
    if pipe is None or run is None:
        return None, None
    from pycaret_server.api.plots import load_run_frame

    try:
        frame = load_run_frame(run, db)
    except Exception:  # noqa: BLE001 - the dataset may be gone; the endpoint still works
        logger.warning("agent-tools: dataset of %s unavailable", d.endpoint_slug, exc_info=True)
        frame = None
    if frame is None:
        return None, None
    target = (run.snapshot or {}).get("target")
    if target in frame.columns:
        frame = frame.drop(columns=[target])
    try:
        expected = get_registry().input_columns(d.endpoint_slug, pipe.stored_path)
    except Exception:  # noqa: BLE001 - unreadable artifact: treat every column as needed
        expected = None
    needed = None if expected is None else {str(c) for c in expected}
    columns: list[dict[str, Any]] = []
    example: dict[str, Any] = {}
    for name in frame.columns:
        required = needed is None or str(name) in needed
        column, value = _describe_column(frame[name], required=required)
        columns.append(column)
        if required:
            example[str(name)] = value
    return columns, {"rows": [example]}


def _member_workspaces(user: User) -> Any:
    # An annotator reaches the labeling queue only, never a model.
    return select(WorkspaceMember.workspace_id).where(
        WorkspaceMember.user_id == user.id, WorkspaceMember.role != "annotator"
    )


@router.get("", response_model=list[AgentToolSummary], summary="List callable models")
def list_agent_tools(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    workspace_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[dict[str, Any]]:
    """Active deployments in the caller's workspaces, newest first.

    ``workspace_id`` narrows to one workspace. Works with a ``predict`` key.
    """
    q = select(Deployment).where(Deployment.status == "active")
    if workspace_id is not None:
        _require_access(user, db, workspace_id)
        q = q.where(Deployment.workspace_id == workspace_id)
    else:
        q = q.where(Deployment.workspace_id.in_(_member_workspaces(user)))
    rows = db.scalars(q.order_by(Deployment.created_at.desc(), Deployment.id).limit(limit)).all()
    return [_summary(db, d) for d in rows]


def _visible_deployment(db: Session, user: User, endpoint_slug: str) -> Deployment:
    d = db.scalar(select(Deployment).where(Deployment.endpoint_slug == endpoint_slug))
    member = d is not None and (
        user.is_superuser
        or db.scalar(_member_workspaces(user).where(WorkspaceMember.workspace_id == d.workspace_id))
        is not None
    )
    if d is None or not member or d.status != "active":
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    return d


@router.get("/{endpoint_slug}", response_model=AgentToolDetail, summary="Describe a callable model")
def get_agent_tool(
    endpoint_slug: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """One active deployment with its input columns and an example request.

    The example holds typical values per column, never a row of the data.
    Columns with ``required: false`` were in the dataset but the model does
    not use them. Works with a ``predict`` key.
    """
    d = _visible_deployment(db, user, endpoint_slug)
    columns, example = _columns(db, d)
    return {**_summary(db, d), "columns": columns, "example_request": example}


# ------------------------------------------------------------------ tool manifest

_JSON_TYPES: dict[str, dict[str, Any]] = {
    "number": {"type": "number"},
    "integer": {"type": "integer"},
    "boolean": {"type": "boolean"},
    "datetime": {"type": "string", "format": "date-time"},
    "string": {"type": "string"},
}


def build_manifest(summary: dict[str, Any], columns: list[dict[str, Any]] | None) -> dict[str, Any]:
    """A deployment as one tool definition any agent framework can load.

    ``input_schema`` is a JSON schema of ``{"rows": [...]}``; a column of unknown type (the
    dataset is gone) leaves the row schema open. Values of a text column are listed as an
    ``enum`` only when ``agent-tools`` would list them (few, repeated categories).
    """
    row: dict[str, Any] = {"type": "object"}
    if columns is not None:
        props: dict[str, Any] = {}
        for c in columns:
            prop = dict(_JSON_TYPES.get(c["type"], {}))
            if c.get("values"):
                prop["enum"] = c["values"]
            props[c["name"]] = {"anyOf": [prop, {"type": "null"}]} if prop else {}
        row = {
            "type": "object",
            "properties": props,
            "required": [c["name"] for c in columns if c.get("required")],
        }
    title = summary.get("title") or summary["slug"]
    target = summary.get("target")
    what = f" It predicts {target}." if target else ""
    task = f" ({summary['task']})" if summary.get("task") else ""
    return {
        "schema_version": "1",
        "name": f"deployment:{summary['slug']}",
        "title": title,
        "description": (
            f"Model {title}{task}, version {summary.get('version') or '?'}.{what} "
            f"Send up to {summary.get('max_rows', MAX_ROWS)} rows per call."
        ),
        "risk": "read",
        "deployment_id": summary["deployment_id"],
        "workspace_id": summary["workspace_id"],
        "version": summary.get("version"),
        "input_schema": {
            "type": "object",
            "properties": {
                "rows": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": summary.get("max_rows", MAX_ROWS),
                    "items": row,
                }
            },
            "required": ["rows"],
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "predictions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "index": {"type": "integer"},
                            "prediction": {},
                            "probabilities": {"type": "object"},
                        },
                    },
                },
                "request_id": {"type": "string"},
            },
        },
        "invoke": {
            "method": "POST",
            "path": f"/api/v1/deployments/{summary['slug']}/predict",
            "auth": summary.get("auth_mode") or "workspace",
            "scope": "predict",
        },
    }


@manifest_router.get(
    "/deployments/{endpoint_slug}/tool-manifest",
    summary="Tool manifest of a deployed model",
)
def get_tool_manifest(
    endpoint_slug: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The deployment as a JSON-schema tool (input and output schema, risk class, how to
    call it). The agent runtime loads ``deployment:<slug>`` tools from here; any other agent
    framework can too. No row of the training data is included. Works with a ``predict`` key.
    """
    d = _visible_deployment(db, user, endpoint_slug)
    columns, _example = _columns(db, d)
    return build_manifest({**_summary(db, d), "max_rows": MAX_ROWS}, columns)
