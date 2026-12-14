"""Pipeline registry + Deployment CRUD + in-house serving.

Three concerns in one router because they're tightly coupled:

1. **Pipelines** — a fitted pipeline that came out of a Run can be *promoted*
   into a workspace-scoped `pipelines` row. Pipelines are reusable across
   projects (via `pipeline_project_links`).

2. **Deployments** — a Deployment is a slug-addressable wrapper around a
   Pipeline. Auth mode, status, basic metrics all live on the row.

3. **Serving** — ``POST /api/v1/deployments/{slug}/predict`` dispatches by
   slug through `DeploymentRegistry`. Who may call it depends on the
   deployment's ``auth_mode`` (see ``_authorise_prediction``).

Route surface (all under ``/api/v1``):

- ``POST   /runs/{run_id}/promote``            — promote a Run's pipeline artifact to a Pipeline row.
- ``GET    /workspaces/{ws_id}/pipelines``     — list.
- ``GET    /pipelines/{id}``                   — fetch.
- ``DELETE /pipelines/{id}``                   — delete.
- ``POST   /pipelines/{id}/deployments``       — create a Deployment.
- ``GET    /workspaces/{ws_id}/deployments``   — list.
- ``GET    /deployments/{id}``                 — fetch (with latency + counts).
- ``DELETE /deployments/{id}``                 — delete.
- ``POST   /deployments/{slug}/predict``       — SERVE.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pycaret.core.errors import PredictSchemaError
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pycaret_server import body_fields, challengers, model_approvals, validation
from pycaret_server.api.project_access import (
    is_workspace_admin,
    require_run_role,
    require_workspace_writer,
)
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.auth.deps import OptionalUser
from pycaret_server.billing.account_limits import (
    check_deployment_create,
    check_endpoint_predictions,
    claim_log_bytes,
)
from pycaret_server.compliance import records as record_keeping
from pycaret_server.config import get_settings
from pycaret_server.db import (
    ApiKey,
    Artifact,
    Deployment,
    DeploymentChallenger,
    Pipeline,
    PredictionLog,
    PublicForm,
    RegisteredModel,
    RegisteredModelVersion,
    Run,
    Trial,
    User,
    get_db,
)
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.images.deployment import image_features_of
from pycaret_server.texts.deployment import text_features_of
from pycaret_server.model_identity import deployment_model_block, model_block, suggest_slug
from pycaret_server.model_names import clean_model_name
from pycaret_server.monitoring.predict_metrics import record_predict_metrics
from pycaret_server.ratelimit import client_ip, enforce_limit
from pycaret_server.row_mapping import check_cells, count_cells, map_columnar
from pycaret_server.serving import get_registry
from pycaret_server.serving_ops import gateway as serving_gateway
from pycaret_server.serving_ops.gateway import ServingTarget

# Cap on input/output rows persisted per PredictionLog row. Total prediction
# count remains exact via PredictionLog.n_rows; this just bounds storage of
# the actual feature/label payloads.
_MAX_LOG_ROWS = 50


def _log_sample(db: Session, d: Deployment, rows: list) -> list | None:
    """The request rows a prediction log keeps; none once today's bytes are used.

    Follows the deployment's record-keeping choices (inputs off, masked columns):
    a masked value is replaced here, so the clear value is never stored.
    """
    kept = record_keeping.stored_inputs(db, d.id, rows[:_MAX_LOG_ROWS])
    if kept is None:
        return None
    size = len(json.dumps(kept, default=str))
    return kept if claim_log_bytes(db, d.workspace_id, size) else None


def _log_outputs(db: Session, d: Deployment, preds: list) -> list | None:
    kept = record_keeping.stored_outputs(db, d.id, preds)
    return None if kept is None else kept[:_MAX_LOG_ROWS]


router = APIRouter(tags=["deployments"])


class ModelAlgorithm(BaseModel):
    id: str = Field(description="Algorithm id, e.g. `lr`.")
    name: str = Field(description="Display name, e.g. `Logistic Regression`.")


class ModelRecipe(BaseModel):
    mode: str = Field(description="`base`, `auto` or `custom`: how the data was prepared.")
    variant_id: str | None = Field(default=None, description="Id of a custom recipe variant.")
    name: str = Field(description="Recipe display name, e.g. `Base`, `Auto`, `Robust`.")


class ModelInfo(BaseModel):
    """Which model answered: ids and display names only, nothing about the data."""

    name: str | None = Field(default=None, description="Name of the promoted model.")
    version: int | None = Field(default=None, description="Version of that model.")
    algorithm: ModelAlgorithm | None = None
    recipe: ModelRecipe
    trial_id: str | None = None
    run_id: str | None = None
    role: str | None = Field(
        default=None,
        description="`champion` or `challenger`: which kind of model answered this request.",
    )
    challenger_id: str | None = Field(
        default=None, description="Id of the challenger that answered, when one did."
    )


class PredictResponse(BaseModel):
    """Body of a successful prediction call.

    Only for a deployment that opted in to decisions, each prediction row also has
    `decision` (`yes`/`no`) and the body has `decision_rule` (`positive_class`,
    `threshold`); otherwise neither key is present.

    Only for a deployment with reason codes on, each prediction row whose `decision` is
    the adverse one also has `reasons` (up to N objects: `rank`, `code`, `text`, `text_en`,
    `text_es`, `impact`, `features`), and the body has `reason_codes` (the table version,
    method and baseline used, or an `error` with a code when the reasons could not be
    computed; the predictions are still returned). Anonymous callers never get reasons.
    """

    model_config = ConfigDict(extra="allow")

    deployment_id: str
    endpoint_slug: str
    predictions: list[Any] = Field(
        description="One object per input row, in order: `index`, `prediction` and, "
        "for classifiers that expose them, `probabilities`."
    )
    latency_ms: float | None = None
    request_id: str
    ignored_columns: list[str] = Field(
        default_factory=list,
        description="Input columns the model was not trained on. They are dropped, not "
        "an error, and listed here so a typo in a column name is visible.",
    )
    column_mapping: dict[str, str] | None = Field(
        default=None,
        description="Only for a `columns` + `values` request: each header that was matched "
        "to a model column (`{header: model column}`).",
    )
    # A dry run (``?dry_run=true`` or ``"dry_run": true``) also answers ``dry_run: true``:
    # the input was validated and scored, but nothing was recorded. Absent on a normal
    # prediction (``extra="allow"``), so the key never appears as ``null``.
    model: ModelInfo | None = Field(
        default=None,
        description="The model behind this route: algorithm, recipe, trial, run and version.",
    )
    # A deployment with feature lookups (feature store) also answers
    # ``feature_lookup``: ``{found, missing, views}``, how many rows found their
    # entity in the online store. Absent otherwise (``extra="allow"``).


_PREDICT_OPENAPI_EXTRA: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {
                "schema": {
                    "type": "object",
                    "anyOf": [{"required": ["rows"]}, {"required": ["columns", "values"]}],
                    "properties": {
                        "columns": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Alternative to `rows`, shaped like a spreadsheet "
                            "range: the header row. Headers are matched to the model's columns "
                            "ignoring case, accents and separators, in any order.",
                        },
                        "values": {
                            "type": "array",
                            "description": "With `columns`: one array of cell values per row "
                            "(blank cell = missing value), at most 5000 rows.",
                            "items": {"type": "array", "items": {}},
                        },
                        "dry_run": {
                            "type": "boolean",
                            "description": "Validate and score without side effects: no "
                            "prediction log, counters, metrics, challenger or shadow copy, "
                            "explanation sampling or prediction-id registration. The response "
                            "has `dry_run: true`. Also accepted as the query parameter "
                            "`?dry_run=true`.",
                        },
                        "rows": {
                            "type": "array",
                            "minItems": 1,
                            "description": "Rows to score. Each is an object keyed by the "
                            "model's feature names (see `GET /deployments/{id}/endpoint` "
                            "for the exact columns and an example of this deployment). Extra keys are "
                            "dropped and named in the response's `ignored_columns`.",
                            "items": {"type": "object", "additionalProperties": True},
                        }
                    },
                }
            }
        },
    },
    # The empty requirement: a ``public`` deployment needs no credential.
    "security": [{"ApiKeyAuth": []}, {"BearerAuth": []}, {}],
}

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")

AUTH_MODES = ("workspace", "api-key", "public")


def _validated_auth_mode(db: Session, user: User, workspace_id: str, payload: dict) -> str:
    """The requested ``auth_mode``; ``public`` is a workspace-admin opt-in."""
    auth_mode = payload.get("auth_mode", "workspace")
    from pycaret_server import demo

    demo.check_deployment_auth_mode(user, auth_mode)
    if auth_mode not in AUTH_MODES:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "auth_mode_must_be_one_of_workspace",
            "auth_mode must be one of workspace | api-key | public",
        )
    if auth_mode == "public" and not is_workspace_admin(db, user, workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "only_a_workspace_admin_can_make_a",
            "only a workspace admin can make a deployment public",
        )
    return auth_mode


# ---------------------------------------------------------------- serialise


def _upload_version_of(db: Session, pipeline_id: str) -> tuple[str, str] | None:
    """``(registered_model_id, version_id)`` of a model imported from a file (``model_upload``)."""
    from pycaret_server.model_upload.service import upload_for_pipeline

    up = upload_for_pipeline(db, pipeline_id)
    if up is None or not up.registered_model_version_id:
        return None
    v = db.get(RegisteredModelVersion, up.registered_model_version_id)
    return (v.registered_model_id, v.id) if v is not None else None


def _serialise_pipeline(p: Pipeline, db: Session | None = None) -> dict:
    # Session-56 UI merge: include the registered_model_{id,version_id}
    # for this Pipeline so the frontend can deep-link to /models/{id}
    # without a second lookup. Pre-session-56 Pipelines (no matching
    # registry row) get nulls — which is the correct historical fact.
    rmv_id: str | None = None
    rm_id: str | None = None
    if db is not None:
        src_trial = db.scalar(select(Trial).where(Trial.fitted_pipeline_id == p.id))
        if src_trial is not None:
            from pycaret_server.db import RegisteredModelVersion as _RMV

            rmv = db.scalar(select(_RMV).where(_RMV.trial_id == src_trial.id))
            if rmv is not None:
                rmv_id = rmv.id
                rm_id = rmv.registered_model_id
        if rmv_id is None:
            rm_id, rmv_id = _upload_version_of(db, p.id) or (None, None)
    return {
        "id": p.id,
        "workspace_id": p.workspace_id,
        "name": p.name,
        "description": p.description,
        "tags": list(p.tags or []),
        "model_id": p.model_id,
        "origin_run_id": p.origin_run_id,
        "stored_path": p.stored_path,
        "sha256": p.sha256,
        "params": dict(p.params or {}),
        "family_id": p.family_id,
        "version": p.version,
        "created_at": p.created_at,
        "created_by": p.created_by,
        "registered_model_id": rm_id,
        "registered_model_version_id": rmv_id,
    }


def _serialise_deployment(
    d: Deployment, latencies: tuple[float | None, float | None], db: Session | None = None
) -> dict:
    return {
        "model": deployment_model_block(db, d) if db is not None else None,
        "id": d.id,
        "workspace_id": d.workspace_id,
        "pipeline_id": d.pipeline_id,
        "endpoint_slug": d.endpoint_slug,
        "status": d.status,
        "auth_mode": d.auth_mode,
        "inference_count": d.inference_count,
        "last_inference_at": d.last_inference_at,
        "p50_latency_ms": latencies[0],
        "p95_latency_ms": latencies[1],
        "error_count": d.error_count,
        "created_at": d.created_at,
        "created_by": d.created_by,
        "decision_rule": d.decision_rule,
        # Control group the batch panel and schedule wizard start with (retention cases: 10).
        "default_control_pct": _default_control_pct(db, d),
        # Emergency override of independent validation still flagging this endpoint (else null).
        "validation_override": validation.override_of_deployment(db, d) if db is not None else None,
    }


def _default_control_pct(db: Session | None, d: Deployment) -> int:
    if db is None:
        return 0
    from pycaret_server.action_monitor import default_control_pct

    return default_control_pct(db, d)


# ----------------------------------------------------- promote Run -> Pipeline


@router.post(
    "/runs/{run_id}/promote",
    status_code=status.HTTP_201_CREATED,
)
def promote_run(
    run_id: str,
    payload: dict,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Promote the ``pipeline_pickle`` artifact of a succeeded Run to a
    workspace-scoped Pipeline row.

    Payload::

        {"name": "iris-v1", "description": "...", "tags": ["baseline"]}
    """
    # Moving a model out of a project into the workspace registry is a write
    # on the project; once promoted, pipelines are workspace-scoped.
    r, _e, p = require_run_role(db, user, run_id, "editor")

    if r.status != "succeeded":
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "run_status_is_status_only_succeeded_runs",
            f"run status is {r.status!r}; only succeeded runs can be promoted",
            status_=r.status,
        )

    # Phase 0-v2: Run-level promote routes through the best Trial.
    # Prefer a pre-Phase-0 ``pipeline_pickle`` Artifact row if one
    # exists (legacy promote path); fall back to the Run's best Trial
    # (``is_best=True``) and use its directly-owned artifact.
    art = db.scalar(
        select(Artifact).where(Artifact.run_id == run_id, Artifact.kind == "pipeline_pickle")
    )
    best_trial = db.scalar(
        select(Trial).where(Trial.run_id == run_id, Trial.is_best.is_(True)).limit(1)
    )
    if art is None and best_trial is not None:
        from pycaret_server.agents.trust import require_server_loadable

        require_server_loadable(best_trial)
    if art is None and (best_trial is None or not best_trial.stored_path):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "run_has_no_promotable_artifact_no_trial",
            "run has no promotable artifact (no Trial with is_best=True, and no legacy pipeline_pickle Artifact)",
        )

    name = clean_model_name(payload.get("name"))
    description = body_fields.text(payload, "description")
    tags = body_fields.text_list(payload, "tags")

    # Versioning: pipelines that share (workspace_id, name) are revisions of
    # the same logical model. Compute family_id + next version by looking
    # up the latest existing row with that name.
    prior = db.scalar(
        select(Pipeline)
        .where(Pipeline.workspace_id == p.workspace_id, Pipeline.name == str(name))
        .order_by(Pipeline.version.desc())
        .limit(1)
    )
    if prior is None:
        family_id = str(uuid.uuid4())
        version = 1
    else:
        family_id = prior.family_id or prior.id
        version = (prior.version or 1) + 1

    if art is not None:
        stored_path = art.path
        sha256 = art.sha256
        model_id = (r.snapshot or {}).get("model_id")
        params = None
    else:
        stored_path = best_trial.stored_path
        sha256 = best_trial.sha256
        model_id = best_trial.model_id
        params = dict(best_trial.params or {})

    pipe = Pipeline(
        workspace_id=p.workspace_id,
        name=str(name),
        description=description,
        tags=tags,
        model_id=model_id,
        origin_run_id=run_id,
        stored_path=stored_path,
        sha256=sha256,
        params=params,
        family_id=family_id,
        version=version,
        created_by=user.id,
    )
    db.add(pipe)
    db.commit()
    db.refresh(pipe)
    return _serialise_pipeline(pipe, db)


# ---------------------------------------------------------------- pipelines


@router.get("/workspaces/{workspace_id}/pipelines")
def list_pipelines(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(Pipeline)
        .where(Pipeline.workspace_id == workspace_id)
        .order_by(Pipeline.created_at.desc())
    ).all()
    return [_serialise_pipeline(p, db) for p in rows]


@router.get("/pipelines/{pipeline_id}")
def get_pipeline(
    pipeline_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    p = db.get(Pipeline, pipeline_id)
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pipeline_not_found", "pipeline not found")
    _require_access(user, db, p.workspace_id)
    return _serialise_pipeline(p, db)


@router.get("/pipelines/{pipeline_id}/versions")
def list_pipeline_versions(
    pipeline_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Return every revision in the same ``family`` as ``pipeline_id``.

    Versioning model: Pipelines that share ``(workspace_id, name)`` are
    revisions of the same logical model and share a ``family_id``. This
    endpoint lists them in version-descending order so the UI can build a
    "rollback to..." picker.
    """
    p = db.get(Pipeline, pipeline_id)
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pipeline_not_found", "pipeline not found")
    _require_access(user, db, p.workspace_id)

    if p.family_id:
        stmt = (
            select(Pipeline)
            .where(
                Pipeline.workspace_id == p.workspace_id,
                Pipeline.family_id == p.family_id,
            )
            .order_by(Pipeline.version.desc())
        )
    else:
        # Older rows without a family_id — fall back to name match.
        stmt = (
            select(Pipeline)
            .where(
                Pipeline.workspace_id == p.workspace_id,
                Pipeline.name == p.name,
            )
            .order_by(Pipeline.created_at.desc())
        )
    rows = db.scalars(stmt).all()
    return {"family_id": p.family_id, "items": [_serialise_pipeline(r, db) for r in rows]}


@router.get("/pipelines/{pipeline_id}/input-schema")
def pipeline_input_schema(
    pipeline_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Return ``{columns, sample_row, target}`` derived from the origin run.

    Used by the deployment Test panel so the JSON-rows textarea can
    pre-fill with a real holdout row from the dataset this pipeline was
    trained on — instead of a hardcoded iris example.
    """
    p = db.get(Pipeline, pipeline_id)
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pipeline_not_found", "pipeline not found")
    _require_access(user, db, p.workspace_id)

    from pycaret_server.model_upload.service import input_schema, upload_for_pipeline

    up = upload_for_pipeline(db, p.id)
    if up is not None:
        return input_schema(up)
    origin = p.origin_run_id
    if not origin:
        return {"columns": [], "sample_row": {}, "target": None}
    run = db.get(Run, origin)
    if run is None:
        return {"columns": [], "sample_row": {}, "target": None}

    # Reuse the helper from runs.py — single source of truth so trial
    # detail + deployment test panel can't drift.
    from pycaret_server.api.runs import _input_schema_for_run

    schema = _input_schema_for_run(run, db)
    return schema or {"columns": [], "sample_row": {}, "target": None}


@router.delete("/pipelines/{pipeline_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_pipeline(
    pipeline_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    p = db.get(Pipeline, pipeline_id)
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pipeline_not_found", "pipeline not found")
    require_workspace_writer(user, db, p.workspace_id)
    # RESTRICT on deployments.pipeline_id means the DB will refuse this delete
    # if any deployment still references it; surface that as a 409.
    if db.scalar(select(Deployment).where(Deployment.pipeline_id == pipeline_id)):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "cannot_delete_pipeline_while_deployments_still_r",
            "cannot delete pipeline while deployments still reference it",
        )
    db.delete(p)
    db.commit()


# ---------------------------------------------------------------- deployments


def _deployment_event_payload(d: Deployment, user: User, extra: dict | None = None) -> dict:
    return {
        "workspace_id": d.workspace_id,
        "deployment_id": d.id,
        "endpoint_slug": d.endpoint_slug,
        "status": d.status,
        "pipeline_id": d.pipeline_id,
        "registered_model_version_id": d.registered_model_version_id,
        "actor_user_id": user.id,
        **(extra or {}),
    }


def _fire_webhook(event_type: str, payload: dict) -> None:
    """Best-effort webhook fan-out; never breaks the request."""
    try:
        from pycaret_server.webhooks import fire_event_async

        fire_event_async(event_type, payload)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("webhook %s fan-out failed", event_type)


def _emit_deployment_event(
    event_type: str, d: Deployment, user: User, extra: dict | None = None
) -> None:
    _fire_webhook(event_type, _deployment_event_payload(d, user, extra))


def _after_create(db: Session, d: Deployment, user: User, slug: str, gated: bool) -> dict:
    """Announce a new deployment, or park it until an approver signs it."""
    out = _serialise_deployment(d, get_registry().latency_percentiles(slug), db)
    if not gated:
        _emit_deployment_event("deployment.created", d, user)
        return out
    row = model_approvals.open_request(
        db, d, model_approvals.GO_LIVE, user, label=d.endpoint_slug
    )
    out["approval"] = {"id": row.id, "state": row.state, "kind": row.kind}
    return out


def _finish_create(db: Session, d: Deployment, user: User, slug: str) -> dict:
    gated = model_approvals.is_required(db, d.workspace_id)
    if gated:
        d.status = model_approvals.PENDING_STATUS
        d.live_since = None
    db.add(d)
    db.commit()
    db.refresh(d)
    return _after_create(db, d, user, slug, gated)


@router.post(
    "/pipelines/{pipeline_id}/deployments",
    status_code=status.HTTP_201_CREATED,
)
def create_deployment(
    pipeline_id: str,
    payload: dict,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Create a Deployment. Payload::

    {"endpoint_slug": "iris-v1", "auth_mode": "workspace"}
    """
    p = db.get(Pipeline, pipeline_id)
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pipeline_not_found", "pipeline not found")
    require_workspace_writer(user, db, p.workspace_id)
    if p.model_id == "onnx":
        from pycaret_server.tracking import onnx_check

        onnx_check.require_enabled()
    if p.model_id == "upload":
        from pycaret_server.model_upload.service import require_servable

        require_servable(str((p.params or {}).get("format", "")))

    slug = payload.get("endpoint_slug")
    if not isinstance(slug, str) or not _SLUG_RE.match(slug):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "endpoint_slug_must_match_a_z0_9",
            "endpoint_slug must match [a-z0-9][a-z0-9-]{1,62}[a-z0-9]",
        )
    auth_mode = _validated_auth_mode(db, user, p.workspace_id, payload)
    check_deployment_create(db, p.workspace_id)

    if db.scalar(select(Deployment).where(Deployment.endpoint_slug == slug)):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "endpoint_slug_slug_already_in_use",
            f"endpoint_slug {slug!r} already in use",
            slug=slug,
        )

    # Back-fill registry IDs so deployments created via the legacy pipeline-
    # based endpoint still show up on the Model registry page. Session-56
    # unified promote stamps both Pipeline + RegisteredModelVersion off the
    # same Trial; here we walk Pipeline → Trial → RegisteredModelVersion to
    # recover the pair. Pipelines from pre-unified-promote era won't have
    # a matching version — those Deployments stay registry-less, which is
    # correct (the old Pipeline never had a governance row).
    rmv_id: str | None = None
    rm_id: str | None = None
    src_trial = db.scalar(select(Trial).where(Trial.fitted_pipeline_id == p.id))
    if src_trial is not None:
        rmv = db.scalar(
            select(RegisteredModelVersion).where(RegisteredModelVersion.trial_id == src_trial.id)
        )
        if rmv is not None:
            rmv_id = rmv.id
            rm_id = rmv.registered_model_id
    if rmv_id is None:
        rm_id, rmv_id = _upload_version_of(db, p.id) or (None, None)

    validation.require_validated(
        db,
        workspace_id=p.workspace_id,
        pipeline_id=p.id,
        version_id=rmv_id,
        actor=user,
        slug=slug,
        action="deploy",
        override=validation.override_from(payload),
        label=p.name,
    )
    d = Deployment(
        workspace_id=p.workspace_id,
        pipeline_id=p.id,
        registered_model_id=rm_id,
        registered_model_version_id=rmv_id,
        trial_id=src_trial.id if src_trial is not None else None,
        run_id=p.origin_run_id,
        endpoint_slug=slug,
        status="active",
        auth_mode=auth_mode,
        live_since=datetime.now(UTC),
        created_by=user.id,
    )
    return _finish_create(db, d, user, slug)


@router.post(
    "/registered-models/{model_id}/versions/{version_id}/deployments",
    status_code=status.HTTP_201_CREATED,
)
def create_deployment_from_version(
    model_id: str,
    version_id: str,
    payload: dict,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Phase 7: create a Deployment that references a
    ``RegisteredModelVersion`` directly (no legacy pipeline detour).

    Body: ``{endpoint_slug, auth_mode?}``. The new Deployment row has
    ``pipeline_id`` left NULL; ``registered_model_id`` +
    ``registered_model_version_id`` are stamped so a future rollback
    can swap version without re-creating the Deployment.
    """
    m = db.get(RegisteredModel, model_id)
    if m is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "registered_model_not_found", "registered model not found"
        )
    require_workspace_writer(user, db, m.workspace_id)
    v = db.get(RegisteredModelVersion, version_id)
    if v is None or v.registered_model_id != model_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "version_not_found", "version not found")
    if not v.deployable:
        # Files logged from code are never loaded by the server (a pickle would run code).
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "registry_version_not_deployable",
            "this version holds files logged from code, which this server does not load; "
            "download them, or register an ONNX file of the run to deploy it",
        )
    slug = payload.get("endpoint_slug")
    if not isinstance(slug, str) or not _SLUG_RE.match(slug):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "endpoint_slug_must_match_a_z0_9",
            "endpoint_slug must match [a-z0-9][a-z0-9-]{1,62}[a-z0-9]",
        )
    auth_mode = _validated_auth_mode(db, user, m.workspace_id, payload)
    check_deployment_create(db, m.workspace_id)
    if db.scalar(select(Deployment).where(Deployment.endpoint_slug == slug)):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "endpoint_slug_slug_already_in_use",
            f"endpoint_slug {slug!r} already in use",
            slug=slug,
        )

    # Session-56 unification: every promote also creates a Pipeline that the
    # predict path keys off (deployments.py:get_predict reads .pkl from
    # Pipeline.id). Walk version → trial → Pipeline to recover it, so a
    # deploy from the registry is fully equivalent to a deploy from the old
    # Pipelines page. Without this back-fill the test-predict panel + the
    # input-schema fetch both fall back to the iris fixture and the actual
    # /predict route 500s with "no saved pipeline".
    pipe_id: str | None = None
    if v.trial_id:
        src_trial = db.get(Trial, v.trial_id)
        if src_trial is not None and src_trial.fitted_pipeline_id:
            pipe_id = src_trial.fitted_pipeline_id
    if pipe_id is None:
        # A model imported from a file has no trial: its upload row links the Pipeline.
        from pycaret_server.model_upload.service import require_servable, upload_for_version

        up = upload_for_version(db, version_id)
        if up is not None and up.pipeline_id:
            pipe_id = up.pipeline_id
            require_servable(up.format)

    validation.require_validated(
        db,
        workspace_id=m.workspace_id,
        pipeline_id=pipe_id,
        version_id=version_id,
        actor=user,
        slug=slug,
        action="deploy",
        override=validation.override_from(payload),
        label=m.name,
    )
    d = Deployment(
        workspace_id=m.workspace_id,
        pipeline_id=pipe_id,
        registered_model_id=model_id,
        registered_model_version_id=version_id,
        trial_id=v.trial_id,
        run_id=v.run_id,
        endpoint_slug=slug,
        status="active",
        auth_mode=auth_mode,
        live_since=datetime.now(UTC),
        created_by=user.id,
    )
    gated = model_approvals.is_required(db, m.workspace_id)
    if gated:
        d.status = model_approvals.PENDING_STATUS
        d.live_since = None
    db.add(d)
    db.commit()
    db.refresh(d)
    # Lineage: registered_model_version → deployment.
    try:
        from pycaret_server.api.connections import record_lineage

        record_lineage(
            db,
            workspace_id=m.workspace_id,
            source_kind="registered_model_version",
            source_id=version_id,
            target_kind="deployment",
            target_id=d.id,
            relation="deployed_from",
            metadata={"slug": slug},
        )
    except Exception:  # noqa: BLE001
        pass
    return _after_create(db, d, user, slug, gated)


@router.get("/pipelines/{pipeline_id}/deploy-suggestion")
def pipeline_deploy_suggestion(
    pipeline_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """A free endpoint slug naming the model (name, algorithm, recipe) and what it serves."""
    p = db.get(Pipeline, pipeline_id)
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pipeline_not_found", "pipeline not found")
    _require_access(user, db, p.workspace_id)
    block = model_block(db, pipeline=p)
    return {"endpoint_slug": suggest_slug(db, p, block), "model": block}


@router.get("/registered-models/{model_id}/versions/{version_id}/deploy-suggestion")
def version_deploy_suggestion(
    model_id: str,
    version_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Same as the pipeline suggestion, for a registry version."""
    m = db.get(RegisteredModel, model_id)
    if m is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "registered_model_not_found", "registered model not found"
        )
    _require_access(user, db, m.workspace_id)
    v = db.get(RegisteredModelVersion, version_id)
    if v is None or v.registered_model_id != model_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "version_not_found", "version not found")
    trial = db.get(Trial, v.trial_id) if v.trial_id else None
    pipe = db.get(Pipeline, trial.fitted_pipeline_id) if trial and trial.fitted_pipeline_id else None
    if pipe is None:
        pipe = Pipeline(name=m.name, model_id=trial.model_id if trial else None, version=v.version)
    block = model_block(db, pipeline=pipe, trial=trial, run_id=v.run_id, version=v.version)
    return {"endpoint_slug": suggest_slug(db, pipe, block), "model": block}


def _get_internal_deployment(db: Session, deployment_id: str) -> Deployment:
    """Fetch an in-house deployment; hidden ``external`` rows are 404.

    External deployments (see ``external_deployments.py``) reuse the table for
    monitoring storage only; they are managed via their own routes.
    """
    d = db.get(Deployment, deployment_id)
    if d is None or d.status == "external":
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    return d


@router.get("/workspaces/{workspace_id}/deployments")
def list_deployments(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(Deployment)
        .where(Deployment.workspace_id == workspace_id, Deployment.status != "external")
        .order_by(Deployment.created_at.desc())
    ).all()
    reg = get_registry()
    return [_serialise_deployment(d, reg.latency_percentiles(d.endpoint_slug), db) for d in rows]


@router.get("/deployments/{deployment_id}")
def get_deployment(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    return _serialise_deployment(d, get_registry().latency_percentiles(d.endpoint_slug), db)


_DTYPE_EXAMPLES: tuple[tuple[str, Any], ...] = (
    ("bool", True),
    ("int", 1),
    ("uint", 1),
    ("float", 1.5),
    ("datetime", "2026-01-01T00:00:00"),
)


def _example_value(dtype: str) -> Any:
    """A type-appropriate placeholder for a column of pandas ``dtype``."""
    d = dtype.lower()
    for prefix, value in _DTYPE_EXAMPLES:
        if d.startswith(prefix):
            return value
    return "text"


def _example_row(schema: dict | None) -> dict[str, Any]:
    """One example row: a real sample row when known, else dtype placeholders."""
    if not schema:
        return {}
    cols = schema.get("columns") or []
    sample = schema.get("sample_row") or {}
    return {
        c["name"]: sample[c["name"]] if c["name"] in sample else _example_value(str(c.get("dtype")))
        for c in cols
    }


def _deployment_schema(db: Session, d: Deployment) -> dict | None:
    """``{columns, sample_row, target}`` of the data a deployment's model was trained on."""
    if not d.pipeline_id:
        return None
    from pycaret_server.model_upload.service import input_schema, upload_for_pipeline

    up = upload_for_pipeline(db, d.pipeline_id)
    if up is not None:
        return input_schema(up)
    pipe = db.get(Pipeline, d.pipeline_id)
    run = db.get(Run, pipe.origin_run_id) if pipe is not None and pipe.origin_run_id else None
    if run is None:
        return None
    from pycaret_server.api.runs import _input_schema_for_run

    try:
        return _input_schema_for_run(run, db)
    except Exception:  # noqa: BLE001 - the dataset may be gone; the URL still works
        return None


@router.get("/deployments/{deployment_id}/endpoint")
def deployment_endpoint(
    deployment_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Everything needed to call this deployment from outside the app.

    Returns the absolute predict URL (from ``PYCARET_PUBLIC_URL`` when set,
    else the request's own base URL), the HTTP method, the access mode and
    what it requires, the scope a key needs, the model's feature columns and
    an example request body built from them.
    """
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    settings = get_settings()
    base = (settings.public_url or settings.public_base_url or str(request.base_url)).rstrip("/")
    schema = _deployment_schema(db, d)
    image_info = image_features_of(db, d)
    text_info = text_features_of(db, d) if image_info is None else None
    predict_path = "predict-image" if image_info is not None else "predict"
    image_extra: dict[str, Any] = {}
    if text_info is not None:
        s = get_settings()
        col = str(text_info["text_column"])
        image_extra = {
            "input_kind": "text",
            "classes": text_info.get("classes", []),
            "text_column": col,
            "text_limits": {
                "max_rows": s.texts_predict_max_rows,
                "max_chars": int(text_info.get("max_chars") or s.texts_max_chars),
                "languages": ["es", "en"],
            },
        }
        schema = {"columns": [{"name": col, "dtype": "object"}], "target": text_info.get("target")}
    if image_info is not None:
        s = get_settings()
        image_extra = {
            "input_kind": "image",
            "classes": image_info.get("classes", []),
            "image_limits": {
                "max_images": s.images_predict_max_images,
                "max_image_mb": s.images_max_image_bytes // (1024 * 1024),
                "formats": ["jpg", "png", "webp"],
            },
        }
        schema = None
    return {
        "deployment_id": d.id,
        "endpoint_slug": d.endpoint_slug,
        "model": deployment_model_block(db, d),
        "status": d.status,
        "url": f"{base}/api/v1/deployments/{d.endpoint_slug}/{predict_path}",
        "method": "POST",
        "auth_mode": d.auth_mode,
        "auth_header": "X-API-Key" if d.auth_mode != "public" else None,
        "required_scope": "predict" if d.auth_mode != "public" else None,
        "cors": d.auth_mode in ("public", "api-key"),
        "openapi_url": f"{base}/api/v1/openapi.json",
        "docs_url": f"{base}/api/docs",
        "columns": (schema or {}).get("columns", []),
        "target": (schema or {}).get("target"),
        "example_request": (
            {"images": [{"name": "photo.jpg", "base64": "<base64 of a jpg, png or webp>"}]}
            if image_info is not None
            else {"rows": [{str(text_info["text_column"]): "Escribe aqui el texto a clasificar"}]}
            if text_info is not None
            else {"rows": [_example_row(schema)]}
        ),
        "input_kind": "rows",
        **image_extra,
    }


@router.delete("/deployments/{deployment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_deployment(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    get_registry().evict(d.endpoint_slug)
    event_payload = _deployment_event_payload(d, user)
    # The public form goes with its deployment even where the database does not enforce the cascade.
    db.execute(delete(PublicForm).where(PublicForm.deployment_id == d.id))
    from pycaret_server.api.comments import delete_comments_for

    delete_comments_for(db, "deployment", d.id)
    db.delete(d)
    db.commit()
    _fire_webhook("deployment.deleted", event_payload)


def _trial_of_pipeline(db: Session, d: Deployment, pipe: Pipeline) -> Trial | None:
    """The trial behind ``pipe``: a former champion's record, or the trial that fitted it."""
    from pycaret_server.db import DeploymentChallenger

    tid = db.scalar(
        select(DeploymentChallenger.trial_id).where(
            DeploymentChallenger.deployment_id == d.id,
            DeploymentChallenger.pipeline_id == pipe.id,
            DeploymentChallenger.trial_id.is_not(None),
        )
    )
    if tid is None:
        tid = db.scalar(select(Trial.id).where(Trial.fitted_pipeline_id == pipe.id).limit(1))
    return db.get(Trial, tid) if tid else None


@router.post("/deployments/{deployment_id}/rollback")
def rollback_deployment(
    deployment_id: str,
    payload: dict,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Repoint a deployment at a different Pipeline in the same family.

    Payload::

        {"pipeline_id": "<uuid>"}

    The target Pipeline must belong to the same workspace AND share the
    deployment's current family_id (or the same name if family_id is unset).
    The in-memory registry is evicted so the next ``/predict`` reloads the
    new artifact.
    """
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    if model_approvals.is_required(db, d.workspace_id) and not is_workspace_admin(
        db, user, d.workspace_id
    ):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "workspace_admin_required",
            "workspace admin required",
        )

    target_id = (payload or {}).get("pipeline_id")
    if not target_id or not isinstance(target_id, str):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "pipeline_id_is_required", "pipeline_id is required"
        )

    target = db.get(Pipeline, target_id)
    if target is None or target.workspace_id != d.workspace_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "target_pipeline_not_in_this_workspace",
            "target pipeline not in this workspace",
        )

    current = db.get(Pipeline, d.pipeline_id)
    if current is None:
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "underlying_pipeline_row_missing",
            "underlying pipeline row missing",
        )
    same_family = current.family_id is not None and current.family_id == target.family_id
    same_name_fallback = current.family_id is None and current.name == target.name
    in_history = (
        db.scalar(
            select(DeploymentChallenger.id).where(
                DeploymentChallenger.deployment_id == d.id,
                DeploymentChallenger.pipeline_id == target.id,
            )
        )
        is not None
    )
    if not (same_family or same_name_fallback or in_history):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "target_pipeline_is_not_in_the_same",
            "target pipeline is not in the same family/name as the current pipeline",
        )

    validation.require_validated(
        db,
        workspace_id=d.workspace_id,
        pipeline_id=target.id,
        actor=user,
        deployment=d,
        action="rollback",
        rollback=True,
        override=validation.override_from(payload),
        label=target.name,
    )
    previous_pipeline_id = d.pipeline_id
    target_trial = _trial_of_pipeline(db, d, target)
    # A model that becomes the champion is no longer its own challenger.
    for other in db.scalars(
        select(DeploymentChallenger).where(
            DeploymentChallenger.deployment_id == d.id,
            DeploymentChallenger.pipeline_id == target.id,
        )
    ).all():
        db.delete(other)
    d.pipeline_id = target.id
    # The action rule follows the model that answers now (recalculated, never
    # dropped silently); when we cannot tell which model that is, it is held
    # for review instead of applying a cut-off chosen for another model.
    from pycaret_server.api.decision import recalibrate_rule

    if target_trial is not None:
        d.trial_id, d.run_id = target_trial.id, target_trial.run_id
        recalibrate_rule(db, d, actor_id=user.id)
    else:
        recalibrate_rule(db, d, actor_id=user.id, review="decision_model_unknown")
    # A new model is now serving: drift references restart from here.
    d.live_since = datetime.now(UTC)
    db.commit()
    db.refresh(d)
    _emit_deployment_event(
        "deployment.rollback", d, user, extra={"previous_pipeline_id": previous_pipeline_id}
    )
    get_registry().evict(d.endpoint_slug)

    p50, p95 = get_registry().latency_percentiles(d.endpoint_slug)
    return _serialise_deployment(d, (p50, p95))


# --------------------------------------------------------- SERVE (by slug)


def _is_member(db: Session, user: User | None, workspace_id: str) -> bool:
    if user is None:
        return False
    if user.is_superuser:
        return True
    try:
        _require_access(user, db, workspace_id)
    except HTTPException:
        return False
    return True


def _key_workspace_mismatch(request: Request, db: Session, workspace_id: str) -> bool:
    """True when the caller used an API key bound to another workspace.

    A bearer JWT wins over a key in ``get_current_user``, so the key only
    authenticated the request when no ``Authorization`` header was sent. A
    key without a workspace binding is a personal key: its owner's
    membership (checked separately) is what counts.
    """
    # Same precedence as ``get_current_user``: X-API-Key, then the legacy name.
    raw = request.headers.get("x-api-key") or request.headers.get("x-pycaret-key")
    if not raw or request.headers.get("authorization"):
        return False
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    key = db.scalar(select(ApiKey).where(ApiKey.token_hash == digest))
    return key is not None and key.workspace_id is not None and key.workspace_id != workspace_id


def _anonymous_denied() -> ApiError:
    return ApiError(
        status.HTTP_401_UNAUTHORIZED,
        "missing_credentials",
        "missing Authorization or X-API-Key header",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _authorise_prediction(request: Request, db: Session, user: User | None, d: Deployment) -> bool:
    """Gate a call to ``d`` by its ``auth_mode``; return whether to log it.

    - ``workspace`` (and any unknown mode): members of the deployment's
      workspace only.
    - ``api-key``: the same, and an API key that authenticated the call
      must be bound to this workspace (or be an unbound personal key).
    - ``public``: anyone, no credential needed (a workspace admin opted in).
      A credential that is sent is still validated. Calls
      from outside the workspace are rate limited per client IP and are not
      written to ``PredictionLog``, so strangers cannot read traffic back or
      skew the owner's drift reference.

    Returns ``True`` when the caller is a workspace member.
    """
    if user is None and d.auth_mode != "public":
        raise _anonymous_denied()
    member = _is_member(db, user, d.workspace_id)
    if d.auth_mode == "public":
        # A call that came with an API key is already counted per key (the
        # auth path); only anonymous callers share the per-IP budget, so one
        # abuser behind a shared egress IP cannot lock the keyed users out.
        if not member and getattr(request.state, "api_key_id", None) is None:
            settings = get_settings()
            enforce_limit(
                request,
                f"public-predict:{d.id}",
                client_ip(request, settings),
                settings.rate_limit_public_predict_ip,
                settings.rate_limit_public_predict_window_seconds,
            )
        return member
    if not member:
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    if _key_workspace_mismatch(request, db, d.workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "this_api_key_is_bound_to_another",
            "this API key is bound to another workspace",
        )
    return True


def _without_internal_ids(block: dict | None) -> dict | None:
    """The ``model`` block minus ``trial_id`` / ``run_id`` (for non-members)."""
    if block is None:
        return None
    return {k: v for k, v in block.items() if k not in ("trial_id", "run_id", "challenger_id")}


def _routing_key(request: Request, payload: dict) -> str | None:
    """Optional key that pins a caller to one model of an A/B split."""
    raw = request.headers.get("x-routing-key") or payload.get("routing_key")
    if isinstance(raw, str | int) and not isinstance(raw, bool):
        return str(raw)[:200] or None
    return None


def _try_challenger(
    db: Session,
    d: Deployment,
    rows: list,
    payload: dict,
    request: Request,
    request_id: str,
    log_call: bool,
    target: ServingTarget | None = None,
):
    """Answer from the A/B challenger this request falls on, if any.

    Returns ``(challenger, predictions, latency_ms, ignored_columns)``. A
    challenger that fails never fails the call: the failure is logged on it
    and ``None`` sends the request to the champion. ``target`` is where the
    deployment's models are computed (in-process or its serving runtime).
    """
    target = target or ServingTarget(mode="in_process")
    try:
        c = challengers.pick_route(db, d, _routing_key(request, payload))
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning("challenger routing failed", exc_info=True)
        return None
    if c is None:
        return None
    pipe = db.get(Pipeline, c.pipeline_id)
    if pipe is None:
        return None
    key = challengers.challenger_key(d.endpoint_slug, c.id)
    try:
        preds, latency, ignored = target.predict(key, pipe.stored_path, rows)
        return c, preds, latency, ignored
    except Exception as exc:  # noqa: BLE001
        if log_call:
            challengers.record_served(
                db,
                c,
                d,
                request_id,
                len(rows),
                latency=None,
                preds=None,
                error=f"{type(exc).__name__}: {exc}"[:2000],
            )
        return None


def _answering_model(db: Session, d: Deployment, served) -> dict | None:
    """The ``model`` block of whoever answered, with its ``role``."""
    if served is None:
        block = deployment_model_block(db, d)
        return {**block, "role": "champion"} if block is not None else None
    c = served[0]
    block = challengers.served_model_block(db, c)
    return {**block, "role": "challenger", "challenger_id": c.id} if block is not None else None


def _ignored_columns(slug: str, path: str, rows: list[dict]) -> list[str]:
    """Row keys the model was not trained on (dropped before scoring).

    Information only: failing to read it never fails a prediction that worked.
    """
    try:
        expected = get_registry().input_columns(slug, path)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning("input columns of %s unavailable", slug, exc_info=True)
        return []
    if expected is None:
        return []
    known = set(expected)
    seen: dict[str, None] = {}
    for row in rows:
        for key in row:
            if str(key) not in known:
                seen.setdefault(str(key), None)
    return list(seen)


def apply_decision_rule(d: Deployment, preds: list[dict]) -> dict | None:
    """Add ``decision`` to the rows when the deployment opted in (see ``api.decision``)."""
    if not d.decision_rule:
        return None
    from pycaret_server.api.decision import apply_rule

    return apply_rule(d, preds)


def _charge_text_units(
    request: Request, d: Deployment, user: User | None, rows: list[Any], info: dict[str, Any]
) -> None:
    """Weighted budgets (500-character units): per deployment, and per IP for strangers.

    The request counts as a whole or not at all: a 429 with ``Retry-After`` leaves the
    budget untouched, so one caller cannot starve the others by hammering.
    """
    from pycaret_server.ratelimit import peek_limit, record_hit
    from pycaret_server.texts import predict as text_predict

    s = get_settings()
    if not s.rate_limit_enabled:
        return
    units = text_predict.request_units(rows, info)
    window = s.rate_limit_text_units_window_seconds
    budgets = [(f"text-units-dep:{d.id}", s.rate_limit_text_units_deployment)]
    if user is None:  # a stranger on a public deployment
        budgets.append(("text-units-ip", s.rate_limit_text_units_ip))
    subjects = [(scope, str(d.id) if scope.startswith("text-units-dep") else client_ip(request, s), lim)
                for scope, lim in budgets]
    for scope, subject, lim in subjects:
        if lim <= 0:
            continue
        cost = min(units, lim)
        retry = peek_limit(request, scope, subject, lim - cost + 1, window)
        if retry:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "text_predict_budget_exceeded",
                "too much text sent for now; try again later or send fewer, shorter texts",
                headers={"Retry-After": str(retry)},
            )
    for scope, subject, lim in subjects:
        if lim > 0:
            for _ in range(min(units, lim)):
                record_hit(request, scope, subject, lim, window)


def _embed_text_rows(
    request: Request, user: User | None, rows: list[Any], info: dict[str, Any], d: Deployment
) -> tuple[list[dict[str, Any]], list[bool]]:
    """Raw text rows of a text classifier -> feature rows (bounded child, coded errors)."""
    from pycaret_server.texts import predict as text_predict
    from pycaret_server.texts.errors import TextError

    s = get_settings()
    if user is not None:  # members and API keys are limited per person; strangers per IP already
        enforce_limit(
            request,
            "text-predict",
            str(user.id),
            s.rate_limit_text_predict_user,
            s.rate_limit_text_predict_window_seconds,
        )
    _charge_text_units(request, d, user, rows, info)
    try:
        return text_predict.embed_rows(rows, info, d.workspace_id)
    except TextError as exc:
        params = dict(exc.params)
        retry = params.pop("retry_after", None)
        headers = {"Retry-After": str(retry)} if retry else None
        code = exc.code
        raise ApiError(exc.status, code, exc.message, headers=headers, **params) from exc


def _with_suppressed(preds: list, skipped: list[int], total: int) -> list:
    """``preds`` with a null, ``suppressed`` entry back at each skipped input position."""
    if not skipped:
        return preds
    gone, it, out = set(skipped), iter(preds), []
    for i in range(total):
        if i in gone:
            out.append({"index": i, "prediction": None, "probabilities": None, "suppressed": True})
        else:
            item = next(it)
            out.append({**item, "index": i} if isinstance(item, dict) and "index" in item else item)
    return out


MAX_PREDICTION_ID_LENGTH = 200


def _prediction_ids(payload: dict, n: int) -> list[str | None] | None:
    """Caller ids of the rows (``prediction_ids``), used to join real answers later."""
    ids = payload.get("prediction_ids")
    if ids is None:
        return None
    if not isinstance(ids, list) or len(ids) != n:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "prediction_ids_invalid",
            "prediction_ids must be a list with one id (text or number, or null) per row",
            max_length=MAX_PREDICTION_ID_LENGTH,
        )
    out: list[str | None] = []
    for v in ids:
        if v is None:
            out.append(None)
        elif isinstance(v, (str, int)) and not isinstance(v, bool) and 0 < len(str(v)) <= MAX_PREDICTION_ID_LENGTH:
            out.append(str(v))
        else:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "prediction_ids_invalid",
                "prediction_ids must be a list with one id (text or number, or null) per row",
                max_length=MAX_PREDICTION_ID_LENGTH,
            )
    return out


def _dry_run_flag(payload: dict, request: Request) -> bool:
    v = payload.get("dry_run")
    if v is None:
        v = request.query_params.get("dry_run")
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes")
    return v is True


def _explain_flag(payload: dict, request: Request) -> bool:
    v = payload.get("explain")
    if v is None:
        v = request.query_params.get("explain")
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes")
    return v is True


def _trace_fields(request: Request, request_id: str, d: Deployment, rows: list) -> dict[str, Any]:
    """``trace_id`` / ``model_version_id`` / ``input_hash`` for the audit columns of a log row.

    The trace id is the trace-id of a valid W3C ``traceparent`` header, else the request id.
    The hash is over the canonical JSON of the rows, so two identical inputs hash the same.
    """
    trace_id = request_id
    try:
        parts = (request.headers.get("traceparent") or "").split("-")
        if len(parts) == 4 and len(parts[1]) == 32 and int(parts[1], 16):
            trace_id = parts[1]
    except ValueError:
        pass
    try:
        blob = json.dumps(rows, sort_keys=True, default=str, separators=(",", ":")).encode()
        input_hash: str | None = hashlib.sha256(blob).hexdigest()
    except (TypeError, ValueError):
        input_hash = None
    return {
        "trace_id": trace_id,
        "model_version_id": d.registered_model_version_id,
        "input_hash": input_hash,
    }


def _log_meta(served: Any, prediction_ids: list[str | None] | None) -> dict | None:
    meta: dict[str, Any] = {}
    if served is not None:
        meta["challenger_id"] = served[0].id
    if prediction_ids is not None:
        meta["ids"] = prediction_ids[:_MAX_LOG_ROWS]
    return meta or None


def _explain_predictions(
    db: Session,
    d: Deployment,
    rows: list,
    preds: list,
    served: Any,
    skipped: list[int],
    text_truncated: Any,
    payload: dict,
) -> dict[str, Any]:
    """``explain=true``: per-row ``explanation`` on the first rows, or ``explanation_error``."""
    from pycaret_server.xai.service import for_prediction

    def err(code: str, detail: str) -> dict[str, Any]:
        return {"explanation_error": {"code": code, "detail": detail}}

    if served is not None:
        return err("explain_not_for_challenger", "this call was answered by a challenger model")
    if text_truncated is not None:
        return err("explain_not_available_for_task", "explanations do not cover text models")
    cls = payload.get("explain_class")
    res = for_prediction(db, d, rows, cls=str(cls) if cls is not None else None)
    if "error" in res:
        return {"explanation_error": res["error"]}
    by_index = res["by_index"]
    merged = []
    for i, p in enumerate(preds):
        e = by_index.get(i)
        if e is not None and isinstance(p, dict):
            merged.append({**p, "explanation": e})
        elif e is not None:
            merged.append({"index": i, "prediction": p, "explanation": e})
        else:
            merged.append(p)
    return {
        "predictions": _with_suppressed(merged, skipped, len(merged) + len(skipped)),
        "explanation_info": res["info"],
    }


def _execute_prediction(
    *,
    d: Deployment,
    payload: dict,
    user: User | None,
    db: Session,
    request: Request,
    authorised: bool | None = None,
) -> dict:
    """Run inference against a specific Deployment row.

    Extracted in session-56 so both the slug-based ``/deployments/{slug}/predict``
    route and the new alias-based ``/inference/{ws}/{model}/predict`` route
    share a single implementation. The alias route picks the right Deployment
    (production version) and forwards here.

    All side effects (PredictionLog, metric ticks, latency stats) are
    bucketed against ``d.endpoint_slug`` so monitoring stays accurate
    regardless of which URL the client hit.
    """
    # Authorise first, so outsiders cannot tell a paused slug from a missing one.
    # ``authorised`` is the answer of a caller (the image routes) that already
    # ran the check, so a public route's rate limit is not charged twice.
    log_call = _authorise_prediction(request, db, user, d) if authorised is None else authorised
    dry_run = _dry_run_flag(payload, request)
    if d.status != "active":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deployment_status_is_status_cannot_serve",
            f"deployment status is {d.status!r}; cannot serve",
            status_=d.status,
        )

    column_mapping: dict[str, str] | None = None
    if "rows" not in payload and "columns" in payload:
        # A spreadsheet range: a header row plus cell values, matched to the
        # model's own column names (see ``row_mapping``).
        expected = None
        if d.pipeline_id and (pipe := db.get(Pipeline, d.pipeline_id)) is not None:
            try:
                expected = serving_gateway.resolve(db, d).input_columns(
                    d.endpoint_slug, pipe.stored_path
                )
            except Exception:  # noqa: BLE001 - no schema: headers are used as written
                expected = None
        rows, column_mapping, dropped = map_columnar(
            payload.get("columns"), payload.get("values"), expected
        )
    else:
        rows = payload.get("rows")
        dropped = []
        if isinstance(rows, list):
            check_cells(count_cells(rows))
    if not isinstance(rows, list) or not rows:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "payload_must_include_a_non_empty_rows",
            "payload must include a non-empty 'rows' list",
        )

    # Spreadsheet functions: people who objected to marketing profiling are not scored at all
    # (no model call, no prediction record); they come back as `prediction: null`.
    skipped: list[int] = []
    n_requested = len(rows)
    if "rows" not in payload and "columns" in payload:
        from pycaret_server.api.compliance import no_identity_error
        from pycaret_server.compliance import suppression

        try:
            skipped = suppression.mask_rows(
                db, d.workspace_id, payload.get("columns") or [], payload.get("values") or [], source="sheets"
            )
        except suppression.NoIdentityColumn as exc:
            raise no_identity_error(exc) from exc
        if skipped:
            gone = set(skipped)
            rows = [r for i, r in enumerate(rows) if i not in gone]
            if not rows:
                return {
                    "deployment_id": d.id,
                    "endpoint_slug": d.endpoint_slug,
                    "predictions": _with_suppressed([], skipped, n_requested),
                    "latency_ms": 0.0,
                    "request_id": str(uuid.uuid4()),
                    "ignored_columns": list(dropped),
                    "column_mapping": column_mapping,
                    **({"dry_run": True} if dry_run else {}),
                }

    # Feature store: the deployment's declared features are read from the online
    # store for each row's entity key (values the caller sent win).
    from pycaret_server.featstore.online import enrich_rows

    feature_lookup = enrich_rows(db, d, rows)

    # Only the rows actually scored count against the monthly prediction volume.
    check_endpoint_predictions(db, d.workspace_id, len(rows))

    # Monitoring v2: caller ids to join real answers later, and explanations on demand.
    prediction_ids = _prediction_ids(payload, len(rows))
    want_explain = _explain_flag(payload, request)

    if authorised is None and image_features_of(db, d) is not None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "image_deployment_use_predict_image",
            "this deployment classifies images; send them to the predict-image route",
        )

    text_truncated: list[bool] | None = None
    if authorised is None and (text_info := text_features_of(db, d)) is not None:
        rows, text_truncated = _embed_text_rows(request, user, rows, text_info, d)

    if not d.pipeline_id:
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "deployment_has_no_pipeline_id_orphaned_row",
            "deployment has no pipeline_id — orphaned row",
        )
    pipe_row = db.get(Pipeline, d.pipeline_id)
    if pipe_row is None:
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "underlying_pipeline_row_missing_deployment_is_or",
            "underlying pipeline row missing — deployment is orphaned",
        )

    request_id = str(uuid.uuid4())
    # In-process (default) or the deployment's dedicated serving runtime.
    target = serving_gateway.resolve(db, d)
    # A dry run always answers from the champion: no challenger routing or bookkeeping.
    served = (
        None
        if dry_run
        else _try_challenger(db, d, rows, payload, request, request_id, log_call, target)
    )
    registry = get_registry()
    latency_before = registry.latency_window(d.endpoint_slug) if dry_run else None
    try:
        if served is not None:
            _c, preds, latency, ignored = served
        else:
            preds, latency, ignored = target.predict(d.endpoint_slug, pipe_row.stored_path, rows)
        ignored = [*ignored, *(c for c in dropped if c not in ignored)]
        if latency_before is not None:
            registry.restore_latency_window(d.endpoint_slug, latency_before)
    except HTTPException as exc:
        if latency_before is not None:
            registry.restore_latency_window(d.endpoint_slug, latency_before)
        # A deliberate, coded refusal from the serving layer (for example
        # ``tracking_onnx_disabled``) keeps its own status and code.
        if log_call and not dry_run and getattr(exc, "code", None) in (
            "serving_runtime_unavailable",
            "serving_runtime_timeout",
        ):
            # A dedicated runtime that is down or too slow is a failed request of
            # this deployment: it counts in its error rate (SLOs, rollout guards).
            from pycaret_server.serving_ops.records import log_prediction

            log_prediction(
                db,
                d,
                request_id=request_id,
                rows=rows,
                preds=None,
                latency_ms=None,
                error=f"{exc.code}: {exc.detail}",
                source=None,
                user_id=user.id if user else None,
            )
            db.commit()
        raise
    except Exception as exc:  # noqa: BLE001
        if latency_before is not None:
            registry.restore_latency_window(d.endpoint_slug, latency_before)
        # Rows that do not fit the model's input schema are the caller's to
        # fix: a coded 422 (the column names are the endpoint's contract).
        schema_error = (
            from_exception(status.HTTP_422_UNPROCESSABLE_CONTENT, exc)
            if isinstance(exc, PredictSchemaError)
            else None
        )
        if not log_call or dry_run:
            # Outsiders on a public deployment (and dry runs) leave no trace in the owner's
            # monitoring (no log, counters or metrics) and see no internals.
            if schema_error is not None:
                raise schema_error from exc
            raise ApiError(
                status.HTTP_400_BAD_REQUEST, "prediction_failed", "prediction failed"
            ) from exc
        d.error_count += 1
        db.add(
            PredictionLog(
                deployment_id=d.id,
                workspace_id=d.workspace_id,
                request_id=request_id,
                **_trace_fields(request, request_id, d, rows),
                n_rows=len(rows),
                latency_ms=None,
                status="error",
                error=f"{type(exc).__name__}: {exc}"[:2000],
                request_sample=_log_sample(db, d, rows),
                response_sample=None,
                user_id=user.id if user else None,
            )
        )
        record_predict_metrics(
            db,
            deployment=d,
            latency_ms=None,
            n_rows=len(rows),
            p50=None,
            p95=None,
            is_error=True,
        )
        db.commit()
        if schema_error is not None:
            raise schema_error from exc
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "prediction_failed_exc",
            f"prediction failed: {exc}",
            exc=exc,
        ) from exc

    if not log_call:
        # Strangers get the yes/no, not the rule behind it (the threshold is the owner's).
        apply_decision_rule(d, preds)
        return {
            "deployment_id": d.id,
            "endpoint_slug": d.endpoint_slug,
            "predictions": _with_suppressed(preds, skipped, n_requested),
            "latency_ms": latency,
            "request_id": request_id,
            "ignored_columns": ignored,
            "column_mapping": column_mapping,
            # Strangers on a public route learn what answered, not internal ids.
            "model": _without_internal_ids(_answering_model(db, d, served)),
            **({"dry_run": True} if dry_run else {}),
            **({"text_truncated": text_truncated} if text_truncated is not None else {}),
            # Explanations would make a public endpoint an oracle for copying the model.
            **(
                {
                    "explanation_error": {
                        "code": "explain_not_for_public",
                        "detail": "explanations are only given to members of the deployment's workspace",
                    }
                }
                if want_explain
                else {}
            ),
        }

    rule_used = apply_decision_rule(d, preds)
    reason_info = None
    if rule_used:
        from pycaret_server.reasoncodes import service as reason_service

        reason_info = reason_service.annotate_online(
            db, d, rows, preds, challenger_served=served is not None
        )
    if dry_run:
        # Validated and scored, nothing recorded: no log, counters, metrics, shadow copy,
        # explanation sampling or prediction-id registration.
        explained_dry: dict[str, Any] = {}
        if want_explain:
            explained_dry = _explain_predictions(
                db, d, rows, preds, None, skipped, text_truncated, payload
            )
        return {
            "deployment_id": d.id,
            "endpoint_slug": d.endpoint_slug,
            "predictions": explained_dry.pop("predictions", _with_suppressed(preds, skipped, n_requested)),
            "latency_ms": latency,
            "request_id": request_id,
            "ignored_columns": ignored,
            "column_mapping": column_mapping,
            "model": _answering_model(db, d, None),
            "dry_run": True,
            **({"decision_rule": rule_used} if rule_used else {}),
            **({"reason_codes": reason_info} if reason_info else {}),
            **({"text_truncated": text_truncated} if text_truncated is not None else {}),
            **({"feature_lookup": feature_lookup} if feature_lookup else {}),
            **explained_dry,
        }
    d.inference_count += len(rows)
    d.last_inference_at = datetime.now(UTC)
    p50, p95 = get_registry().latency_percentiles(d.endpoint_slug)
    d.p50_latency_ms = p50
    d.p95_latency_ms = p95

    db.add(
        PredictionLog(
            deployment_id=d.id,
            workspace_id=d.workspace_id,
            request_id=request_id,
            **_trace_fields(request, request_id, d, rows),
            n_rows=len(rows),
            latency_ms=latency,
            status="ok",
            error=None,
            request_sample=_log_sample(db, d, rows),
            response_sample=_log_outputs(db, d, preds),
            meta=_log_meta(served, prediction_ids),
            user_id=user.id if user else None,
        )
    )
    if served is not None:
        challengers.record_served(
            db, served[0], d, request_id, len(rows), latency=latency, preds=preds, error=None
        )
    record_predict_metrics(
        db,
        deployment=d,
        latency_ms=latency,
        n_rows=len(rows),
        p50=p50,
        p95=p95,
        is_error=False,
    )
    db.commit()

    if served is None:
        # Shadow challengers get a copy; it is queued, never awaited.
        try:
            challengers.submit_shadows(db, d, request_id, rows, target=target)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).warning("shadow dispatch failed", exc_info=True)
        # A sample of production rows is explained in the background (monitoring v2).
        try:
            from pycaret_server.xai.service import maybe_sample

            if text_truncated is None:
                maybe_sample(db, d, request_id, rows, prediction_ids)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).warning("explanation sampling failed", exc_info=True)

    out_preds = _with_suppressed(preds, skipped, n_requested)
    explained: dict[str, Any] = {}
    if want_explain:
        explained = _explain_predictions(db, d, rows, preds, served, skipped, text_truncated, payload)
    return {
        "deployment_id": d.id,
        "endpoint_slug": d.endpoint_slug,
        "predictions": explained.pop("predictions", out_preds),
        "latency_ms": latency,
        "request_id": request_id,
        "trace_id": _trace_fields(request, request_id, d, rows)["trace_id"],
        "ignored_columns": ignored,
        "column_mapping": column_mapping,
        "model": _answering_model(db, d, served),
        **({"decision_rule": rule_used} if rule_used else {}),
        **({"reason_codes": reason_info} if reason_info else {}),
        **({"text_truncated": text_truncated} if text_truncated is not None else {}),
        **({"feature_lookup": feature_lookup} if feature_lookup else {}),
        **({"prediction_ids": prediction_ids} if prediction_ids is not None else {}),
        **explained,
    }


@router.post(
    "/deployments/{endpoint_slug}/predict",
    response_model=PredictResponse,
    summary="Predict with a deployment",
    openapi_extra=_PREDICT_OPENAPI_EXTRA,
)
def predict(
    endpoint_slug: str,
    payload: dict,
    request: Request,
    user: OptionalUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Run inference against a deployment: the stable public URL of a model.

    ``POST /api/v1/deployments/{endpoint_slug}/predict`` with body
    ``{"rows": [{<feature>: <value>, ...}]}`` (or, shaped like a spreadsheet
    range, ``{"columns": [<header>...], "values": [[<cell>...]...]}``: headers
    are matched to the model's columns in any order, see ``column_mapping`` in
    the response). Callable from anywhere
    (browser, server, notebook), depending on the deployment's access mode:

    - ``public``: no credential needed (rate limited per client IP).
    - ``api-key``: send ``X-API-Key: pck_...`` with the ``predict`` scope (a
      ``write`` key also works). A key without it gets 403.
    - ``workspace``: workspace members only (session or API key).

    The columns the model expects and a ready-made example body for this
    deployment come from ``GET /deployments/{deployment_id}/endpoint``.
    Browsers on any origin may call ``public`` and ``api-key`` deployments
    (CORS, credentials not allowed).

    Columns the model was not trained on are dropped, not rejected; their names
    come back in ``ignored_columns``. Missing values (``null``) in a feature
    are filled with the training median for numeric columns (models built in
    Studio); a missing column or a non-numeric value in a numeric column is a
    422 with a ``code``.

    A deployment with feature lookups (``PUT /deployments/{id}/feature-lookups``)
    needs only the entity key in each row (for example ``customer_id``): the
    other features are read from the online feature store, and the response
    says how many rows found their entity (``feature_lookup``).

    Version-pinned: a slug always serves one specific Pipeline. For an
    "always-production" URL that survives version rollovers, see
    ``POST /inference/{workspace_id}/{model_name}/predict`` below.
    """
    d = db.scalar(select(Deployment).where(Deployment.endpoint_slug == endpoint_slug))
    if user is None and (d is None or d.auth_mode != "public"):
        raise _anonymous_denied()
    if d is None or d.status == "external":
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    return _execute_prediction(d=d, payload=payload, user=user, db=db, request=request)


# ─── ALIAS-BASED INFERENCE (MLflow-style "Champion" routing) ────────────


def _alias_deployment(
    db: Session, user: User | None, workspace_id: str, model_name: str
) -> Deployment:
    """The active deployment of the production version of ``model_name`` (or a coded error)."""
    # Callers outside the workspace may only reach a ``public`` deployment,
    # and every miss looks the same to them so model names and version
    # state of other tenants cannot be probed.
    member = _is_member(db, user, workspace_id)
    m = db.scalar(
        select(RegisteredModel).where(
            RegisteredModel.workspace_id == workspace_id,
            RegisteredModel.name == model_name,
        )
    )
    d = None
    if m is not None and m.current_version_id:
        # Most-recent active deployment of the production version (canary /
        # multi-region: the latest-created wins, sufficient for V1).
        d = db.scalar(
            select(Deployment)
            .where(
                Deployment.registered_model_version_id == m.current_version_id,
                Deployment.status == "active",
            )
            .order_by(Deployment.created_at.desc())
            .limit(1)
        )
    if not member and (d is None or d.auth_mode != "public"):
        if user is None:
            raise _anonymous_denied()
        raise ApiError(status.HTTP_404_NOT_FOUND, "model_not_found", "model not found")
    if m is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "model_model_name_not_found_in_workspace",
            f"model {model_name!r} not found in workspace {workspace_id}",
            model_name=model_name,
            workspace_id=workspace_id,
        )
    if not m.current_version_id:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "model_model_name_has_no_production_version",
            f"model {model_name!r} has no production version — promote one first",
            model_name=model_name,
        )
    if d is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "model_model_name_is_in_production_but",
            f"model {model_name!r} is in production but no active deployment serves "
            f"version {m.current_version_id}. Deploy the production version on the "
            "Model Registry page to enable alias routing.",
            model_name=model_name,
            current_version_id=m.current_version_id,
        )
    return d


@router.post(
    "/inference/{workspace_id}/{model_name}/predict",
    response_model=PredictResponse,
    summary="Predict with the production version of a model",
    openapi_extra=_PREDICT_OPENAPI_EXTRA,
)
def predict_via_alias(
    workspace_id: str,
    model_name: str,
    payload: dict,
    request: Request,
    user: OptionalUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Run inference against the current **production** version of a model.

    URL shape mirrors how MLflow / SageMaker model aliases work::

        POST https://<host>/api/v1/inference/<workspace_id>/<model_name>/predict
        body: {"rows": [...]}

    Resolution chain:

    1. ``RegisteredModel`` keyed by ``(workspace_id, model_name)``.
    2. ``current_version_id`` → the production-status version (we keep this
       in lock-step with the status workflow: ``setStatus(...,
       set_current=True)`` when transitioning to production).
    3. The Deployment whose ``registered_model_version_id`` matches. If
       multiple deployments serve the same version (canary / multi-region),
       the most-recently-created active one wins.

    Why this matters: clients code once against a stable URL. When you
    promote v2 → v3 in the registry, no client config has to change — the
    next request hits v3 automatically. This is the foundation for the
    A/B testing, canary, blue/green features that unlock on top of it
    (each one becomes a routing policy on the alias).

    Errors:
      - 404 "model not found" — no RegisteredModel with that name.
      - 404 "no production version" — model has no version in production.
      - 404 "no deployment for production version" — version is in
        production but no Deployment endpoint serves it yet (the user
        needs to click Deploy on the Model Registry page).
    """
    d = _alias_deployment(db, user, workspace_id, model_name)
    return _execute_prediction(d=d, payload=payload, user=user, db=db, request=request)


# --------------------------------------------------------- prediction logs


@router.get("/deployments/{deployment_id}/prediction-logs")
def list_prediction_logs(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
    status_filter: str | None = None,
) -> dict:
    """Paginated read of prediction logs for a deployment.

    Sorted newest-first. ``limit`` clamped to [1, 500]. Use ``status_filter='ok'``
    or ``status_filter='error'`` to scope to a single class.
    """
    d = db.get(Deployment, deployment_id)
    if d is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    _require_access(user, db, d.workspace_id)

    limit = max(1, min(500, limit))
    offset = max(0, offset)

    stmt = select(PredictionLog).where(PredictionLog.deployment_id == deployment_id)
    if status_filter in ("ok", "error"):
        stmt = stmt.where(PredictionLog.status == status_filter)
    stmt = stmt.order_by(PredictionLog.created_at.desc()).limit(limit).offset(offset)

    rows = db.scalars(stmt).all()
    return {
        "deployment_id": deployment_id,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": r.id,
                "request_id": r.request_id,
                "created_at": r.created_at.isoformat(),
                "n_rows": r.n_rows,
                "latency_ms": r.latency_ms,
                "status": r.status,
                "error": r.error,
                "request_sample": r.request_sample,
                "response_sample": r.response_sample,
                "user_id": r.user_id,
                # Audit trail (api-only-ui): which trace, which registered version, which input.
                "trace_id": r.trace_id,
                "model_version_id": r.model_version_id,
                "input_hash": r.input_hash,
            }
            for r in rows
        ],
    }
