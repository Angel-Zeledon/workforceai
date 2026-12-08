"""Evaluate a deployed model on your own file of real outcomes.

- ``POST   /deployments/{ref}/evaluations``  multipart ``file`` (+ ``target``): score and compare
- ``GET    /deployments/{ref}/evaluations``  history
- ``GET    /evaluations/{id}``
- ``DELETE /evaluations/{id}``

The file is scored synchronously (up to 50 000 rows, 10 MB) and is not stored.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import batch_predictions as svc
from pycaret_server import holdout
from pycaret_server.api.batch_predictions import _get_deployment
from pycaret_server.api.deployments import _deployment_schema
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import HoldoutEvaluation, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.serving import get_registry

router = APIRouter(tags=["evaluations"])


def _serialise(e: HoldoutEvaluation, *, full: bool = True) -> dict:
    out = {
        "id": e.id,
        "deployment_id": e.deployment_id,
        "filename": e.filename,
        "target": e.target,
        "task": e.task,
        "n_rows": e.n_rows,
        "metrics": e.metrics or {},
        "verdict": (e.details or {}).get("verdict"),
        "created_at": e.created_at.isoformat() if e.created_at else None,
        "created_by": e.created_by,
    }
    if full:
        out["details"] = e.details or {}
    return out


@router.post(
    "/deployments/{deployment_ref}/evaluations",
    status_code=status.HTTP_201_CREATED,
    summary="Evaluate the model on a file with real outcomes",
)
def create_evaluation(
    deployment_ref: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File(...)],
    target: Annotated[str | None, Form()] = None,
) -> dict:
    """Upload a CSV / Excel / Parquet file that has the model's inputs and the real outcome.

    ``target`` is the outcome column (default: the model's own target).
    """
    from pycaret_server.retraining import current_model_metrics, deployment_task

    d = _get_deployment(db, deployment_ref)
    require_workspace_writer(user, db, d.workspace_id)
    enforce_limit(request, "holdout-evaluation", user.id, 10, 60)
    if d.status != "active":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deployment_status_is_status_cannot_serve",
            f"deployment status is {d.status!r}; cannot serve",
            status_=d.status,
        )
    fmt = svc.detect_format(file.filename)
    if fmt is None:
        raise ApiError(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "unsupported_file_type_upload_a_csv_xlsx",
            "unsupported file type; upload a .csv, .xlsx or .parquet file",
        )
    blob = file.file.read(holdout.MAX_BYTES + 1)
    if len(blob) > holdout.MAX_BYTES:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "upload_exceeds_value_mb_cap",
            f"upload exceeds {holdout.MAX_BYTES // (1024 * 1024)} MB cap",
            value=holdout.MAX_BYTES // (1024 * 1024),
        )
    if not blob:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "uploaded_file_is_empty", "uploaded file is empty"
        )
    try:
        df = svc.read_frame(blob, fmt[0])
    except svc.BatchError as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "evaluation_file_unreadable", str(exc)[:300],
            reason=str(exc)[:300],
        ) from exc
    if len(df) > holdout.MAX_ROWS:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "evaluation_too_many_rows",
            f"at most {holdout.MAX_ROWS} rows can be evaluated at once",
            max=holdout.MAX_ROWS,
        )
    schema = _deployment_schema(db, d) or {}
    column = (target or "").strip() or schema.get("target")
    if not column or column not in df.columns:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "evaluation_target_missing",
            f"the file has no outcome column {column!r}",
            target=column or "",
        )
    labelled = df[df[column].notna()]
    dropped = int(len(df) - len(labelled))
    if labelled.empty:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "evaluation_no_outcomes",
            "the outcome column has no values",
        )
    try:
        uri = svc._artifact_uri(db, d)  # noqa: SLF001
        expected, warnings = svc._expected_columns(db, d, uri)  # noqa: SLF001
        features = labelled.drop(columns=[column])
        model_input = svc.validate_columns(features, expected, ignore_extra=True)
        preds, _ms = get_registry().predict_frame(d.endpoint_slug, uri, model_input)
    except svc.BatchError as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "evaluation_file_unreadable", str(exc)[:300],
            reason=str(exc)[:300],
        ) from exc
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "evaluation_prediction_failed",
            f"the model could not score this file: {type(exc).__name__}",
        ) from exc
    task = holdout.infer_task(deployment_task(db, d), labelled[column])
    y_pred = preds["prediction"]
    if task == "classification":
        metrics, details = holdout.classification_metrics(labelled[column], y_pred)
    else:
        metrics, details = holdout.regression_metrics(labelled[column], y_pred)
    details.update(
        {
            "verdict": holdout.verdict(task, metrics),
            "rows_without_outcome": dropped,
            "duplicate_rows": int(model_input.duplicated().sum()),
            "warnings": warnings,
            "training_metrics": {
                k: v
                for k, v in (current_model_metrics(db, d) or {}).items()
                if isinstance(v, (int, float)) and not isinstance(v, bool)
            },
        }
    )
    ev = HoldoutEvaluation(
        workspace_id=d.workspace_id,
        deployment_id=d.id,
        pipeline_id=d.pipeline_id,
        filename=(file.filename or "")[:255] or None,
        target=str(column)[:255],
        task=task,
        n_rows=int(len(labelled)),
        metrics=metrics,
        details=details,
        created_by=user.id,
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)
    return _serialise(ev)


@router.get("/deployments/{deployment_ref}/evaluations", summary="Holdout evaluations of an endpoint")
def list_evaluations(
    deployment_ref: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict]:
    d = _get_deployment(db, deployment_ref)
    _require_access(user, db, d.workspace_id)
    rows = db.scalars(
        select(HoldoutEvaluation)
        .where(HoldoutEvaluation.deployment_id == d.id)
        .order_by(HoldoutEvaluation.created_at.desc())
        .limit(100)
    )
    return [_serialise(e, full=False) for e in rows]


def _get(db: Session, user: Any, evaluation_id: str) -> HoldoutEvaluation:
    e = db.get(HoldoutEvaluation, evaluation_id)
    if e is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "evaluation_not_found", "evaluation not found")
    _require_access(user, db, e.workspace_id)
    return e


@router.get("/evaluations/{evaluation_id}", summary="One holdout evaluation")
def get_evaluation(
    evaluation_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    return _serialise(_get(db, user, evaluation_id))


@router.delete(
    "/evaluations/{evaluation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a holdout evaluation",
)
def delete_evaluation(
    evaluation_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    e = _get(db, user, evaluation_id)
    require_workspace_writer(user, db, e.workspace_id)
    db.delete(e)
    db.commit()
