"""Image prediction routes and the image view of a run's results.

``POST /deployments/{slug}/predict-image`` and its alias twin take photos
(multipart ``file`` parts, or JSON with base64) and answer like ``/predict``:
the label, the probabilities and the ``model`` block. Authorisation, the public
rate limit, logs and metrics are those of ``/predict`` (they run in
``_execute_prediction``); the embedding happens before it, in a bounded pool.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, Request, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.deployments import (
    _PREDICT_OPENAPI_EXTRA,
    PredictResponse,
    _alias_deployment,
    _anonymous_denied,
    _authorise_prediction,
    _execute_prediction,
)
from pycaret_server.auth import CurrentUser
from pycaret_server.auth.deps import OptionalUser
from pycaret_server.config import get_settings
from pycaret_server.db import Deployment, get_db
from pycaret_server.errors import ApiError
from pycaret_server.images.deployment import image_features_of
from pycaret_server.images.errors import ImageError
from pycaret_server.images.predict import (
    PredictImage,
    admission,
    embed_rows,
    images_from_json,
    run_bounded,
)
from pycaret_server.images.upload import timed_stream
from pycaret_server.ratelimit import enforce_limit

_log = logging.getLogger(__name__)
router = APIRouter(tags=["images"])

_MULTIPART_KEYS = ("file", "files", "image", "images")

_IMAGE_OPENAPI: dict[str, Any] = {
    **_PREDICT_OPENAPI_EXTRA,
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "properties": {
                        "file": {
                            "type": "array",
                            "items": {"type": "string", "format": "binary"},
                            "description": "One or more jpg, png or webp images.",
                        }
                    },
                }
            },
            "application/json": {
                "schema": {
                    "type": "object",
                    "properties": {
                        "images": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string"},
                                    "base64": {"type": "string"},
                                },
                            },
                        }
                    },
                }
            },
        },
    },
}


def _err(exc: ImageError) -> ApiError:
    code = exc.code
    return ApiError(exc.status, code, exc.message, **exc.params)


def _declared_ok(request: Request) -> None:
    """Refuse an oversize or length-less body before it takes a place in the line."""
    s = get_settings()
    max_body = s.images_predict_max_body_bytes
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > max_body:
        raise _err(
            ImageError(
                "image_predict_body_too_large",
                "the request is larger than the allowed size",
                status=413,
                cap_mb=max_body // (1024 * 1024),
            )
        )
    ctype = (request.headers.get("content-type") or "").lower()
    if ctype.startswith("multipart/form-data") and declared is None:
        raise _err(
            ImageError(
                "image_predict_length_required",
                "send the request with a Content-Length header",
                status=411,
            )
        )


def _timeout() -> ApiError:
    return ApiError(
        status.HTTP_408_REQUEST_TIMEOUT,
        "images_upload_timeout",
        "the upload was too slow or stalled; try again on a faster connection",
    )


async def _read_images(request: Request) -> list[PredictImage]:
    s = get_settings()
    max_body = s.images_predict_max_body_bytes
    max_img = s.images_max_image_bytes
    ctype = (request.headers.get("content-type") or "").lower()
    if ctype.startswith("multipart/form-data"):
        try:
            with anyio.fail_after(s.images_predict_total_seconds):
                form = await request.form(max_files=s.images_predict_max_images + 1, max_fields=16)
        except TimeoutError as exc:
            raise _timeout() from exc
        out: list[PredictImage] = []
        try:
            for key in _MULTIPART_KEYS:
                for part in form.getlist(key):
                    if not hasattr(part, "read"):
                        continue
                    with anyio.fail_after(s.images_predict_total_seconds):
                        data = await part.read(max_img + 1)
                    if len(data) > max_img:
                        raise _err(
                            ImageError(
                                "image_predict_body_too_large",
                                "an image is larger than the allowed size",
                                status=413,
                                cap_mb=max_img // (1024 * 1024),
                            )
                        )
                    out.append(PredictImage(name=(part.filename or key)[:120], data=data))
        finally:
            await form.close()
        if not out:
            raise _err(ImageError("image_predict_no_images", "send at least one image", status=422))
        if len(out) > s.images_predict_max_images:
            raise _err(
                ImageError(
                    "image_predict_over_limit",
                    f"at most {s.images_predict_max_images} images per request",
                    status=413,
                    cap=s.images_predict_max_images,
                )
            )
        return out
    # JSON: read at most the cap.
    chunks: list[bytes] = []
    total = 0
    try:
        async for chunk in timed_stream(
            request, idle=s.images_predict_idle_seconds, total=s.images_predict_total_seconds
        ):
            total += len(chunk)
            if total > max_body:
                raise _err(
                    ImageError(
                        "image_predict_body_too_large",
                        "the request is larger than the allowed size",
                        status=413,
                        cap_mb=max_body // (1024 * 1024),
                    )
                )
            chunks.append(chunk)
    except TimeoutError as exc:
        raise _timeout() from exc
    import json

    try:
        body = json.loads(b"".join(chunks) or b"null")
    except ValueError as exc:
        raise _err(
            ImageError("image_payload_invalid", "the body is not valid JSON", status=422)
        ) from exc
    try:
        return images_from_json(body, max_img, s.images_predict_max_images)
    except ImageError as exc:
        raise _err(exc) from exc


def _predict_sync(
    *,
    d: Deployment,
    items: list[PredictImage],
    user: Any,
    db: Session,
    request: Request,
    authorised: bool,
) -> dict[str, Any]:
    info = image_features_of(db, d)
    if info is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "deployment_not_image_model",
            "this deployment does not classify images; use its predict route with rows",
        )
    try:
        rows = run_bounded(embed_rows, items, info)
    except ImageError as exc:
        raise _err(exc) from exc
    result = _execute_prediction(
        d=d, payload={"rows": rows}, user=user, db=db, request=request, authorised=authorised
    )
    for pred, it, row in zip(result["predictions"], items, rows, strict=False):
        pred["name"] = it.name
        pred["image_sha256"] = row["image_sha256"]
    result["input_kind"] = "image"
    return result


async def _serve(d: Deployment, request: Request, user: Any, db: Session) -> dict[str, Any]:
    authorised = await run_in_threadpool(_authorise_prediction, request, db, user, d)
    if d.status != "active":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deployment_status_is_status_cannot_serve",
            f"deployment status is {d.status!r}; cannot serve",
            status_=d.status,
        )
    s = get_settings()
    if user is not None:  # members and API keys are limited too, per person
        enforce_limit(
            request,
            "image-predict",
            str(user.id),
            s.rate_limit_image_predict_user,
            s.rate_limit_image_predict_window_seconds,
        )
    _declared_ok(request)  # an oversize body never takes a place in the line
    try:
        with admission():  # taken before the body is read, so a flood buffers nothing
            items = await _read_images(request)
            return await run_in_threadpool(
                _predict_sync,
                d=d,
                items=items,
                user=user,
                db=db,
                request=request,
                authorised=authorised,
            )
    except ImageError as exc:
        raise _err(exc) from exc


@router.post(
    "/deployments/{endpoint_slug}/predict-image",
    response_model=PredictResponse,
    summary="Classify images with a deployment",
    openapi_extra=_IMAGE_OPENAPI,
)
async def predict_image(
    endpoint_slug: str,
    request: Request,
    user: OptionalUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Classify one or more photos with an image-classifier deployment.

    Send `multipart/form-data` with one or more `file` parts, or JSON
    `{"images": [{"name": "a.jpg", "base64": "..."}]}`. Same access modes as
    `/predict`. At most 8 images per request, 8 MB and 12 megapixels each, jpg,
    png or webp (checked by content). The answer has `prediction` and
    `probabilities` per image, plus the `model` block.
    """
    d = db.scalar(select(Deployment).where(Deployment.endpoint_slug == endpoint_slug))
    if user is None and (d is None or d.auth_mode != "public"):
        raise _anonymous_denied()
    if d is None or d.status == "external":
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    return await _serve(d, request, user, db)


@router.post(
    "/inference/{workspace_id}/{model_name}/predict-image",
    response_model=PredictResponse,
    summary="Classify images with the production version of a model",
    openapi_extra=_IMAGE_OPENAPI,
)
async def predict_image_via_alias(
    workspace_id: str,
    model_name: str,
    request: Request,
    user: OptionalUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Same as `predict-image`, addressed by the model's production alias."""
    d = await run_in_threadpool(_alias_deployment, db, user, workspace_id, model_name)
    return await _serve(d, request, user, db)


# ------------------------------------------------------------- run results

_RESULT_CACHE: dict[str, dict[str, Any]] = {}
EXAMPLES_PER_CELL = 6
TOP_MISTAKES = 12


@router.get("/runs/{run_id}/trials/{trial_id}/image-results")
def image_results(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Confusion matrix with example photos per cell and the most confident mistakes.

    Computed on the same holdout the Results charts use. Photos are fetched
    through the authorised thumbnail route of the image source.
    """
    from pycaret_server.api.runs import _trial_access

    run, trial = _trial_access(run_id, trial_id, user, db, "viewer")
    snap = run.snapshot or {}
    info = snap.get("image_features")
    if not isinstance(info, dict):
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "run_is_not_an_image_run",
            "this run was not trained on images",
        )
    if not trial.stored_path:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "trial_has_no_stored_pipeline_artifact_yet",
            "Trial has no stored pipeline artifact yet.",
        )
    key = f"{trial.id}:{trial.sha256}"
    if key in _RESULT_CACHE:
        return _RESULT_CACHE[key]
    from types import SimpleNamespace

    from pycaret_server.db import DataSource

    src = db.get(DataSource, info.get("source_id")) if info.get("source_id") else None
    source_ok = src is not None and src.kind == "images" and src.workspace_id == _ws(db, run)
    run_ns = SimpleNamespace(id=run.id, snapshot=dict(snap))
    stored = trial.stored_path
    out = _compute_image_results(run_ns, stored, db)
    out["source_id"] = src.id if source_ok and src is not None else None
    out["source_available"] = bool(source_ok)
    if len(_RESULT_CACHE) >= 32:
        _RESULT_CACHE.pop(next(iter(_RESULT_CACHE)))
    _RESULT_CACHE[key] = out
    return out


def _ws(db: Session, run: Any) -> str | None:
    from pycaret_server.runs.orchestrator import _run_workspace_id

    return _run_workspace_id(run.id)


def _compute_image_results(run: Any, stored_path: str, db: Session) -> dict[str, Any]:
    import numpy as np
    from sklearn.model_selection import train_test_split

    from pycaret_server.api.plots import _load_pipeline_artifact, _repaired_frame, load_run_frame

    snap = run.snapshot
    target = snap.get("target")
    df = load_run_frame(run, db)
    if df is None or not target or target not in df.columns:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "not_found",
            "Could not load the holdout dataset referenced by the run snapshot.",
        )
    df = _repaired_frame("classification", df, target, snap)
    y = df[target]
    X = df.drop(columns=[target])
    _xtr, x_te, _ytr, y_te = train_test_split(
        X,
        y,
        train_size=float(snap.get("train_size", 0.7)),
        random_state=int(snap.get("session_id") or 0),
        stratify=y,
    )
    pipe = _load_pipeline_artifact(stored_path)
    pred = np.asarray(pipe.predict(x_te))
    conf = np.full(len(pred), np.nan)
    if hasattr(pipe, "predict_proba"):
        try:
            proba = pipe.predict_proba(x_te)
            classes_p = list(getattr(pipe, "classes_", []))
            idx = {c: i for i, c in enumerate(classes_p)}
            conf = np.array([proba[r, idx[p]] if p in idx else np.nan for r, p in enumerate(pred)])
        except Exception:  # noqa: BLE001
            pass
    classes = sorted({str(c) for c in y_te} | {str(c) for c in pred})
    pos = {c: i for i, c in enumerate(classes)}
    matrix = [[0] * len(classes) for _ in classes]
    shas = x_te["image_sha256"].astype(str).tolist() if "image_sha256" in x_te.columns else []
    cells: dict[tuple[str, str], list[dict[str, Any]]] = {}
    mistakes: list[dict[str, Any]] = []
    for r, (a, p) in enumerate(
        zip(y_te.astype(str).tolist(), pred.astype(str).tolist(), strict=True)
    ):
        matrix[pos[a]][pos[p]] += 1
        if a == p or not shas:
            continue
        c = None if np.isnan(conf[r]) else round(float(conf[r]), 4)
        item = {"sha256": shas[r], "actual": a, "predicted": p, "confidence": c}
        cells.setdefault((a, p), []).append(item)
        mistakes.append(item)
    for items in cells.values():
        items.sort(key=lambda i: -(i["confidence"] or 0))
    mistakes.sort(key=lambda i: -(i["confidence"] or 0))
    total = int(sum(sum(r) for r in matrix))
    correct = int(sum(matrix[i][i] for i in range(len(classes))))
    return {
        "classes": classes,
        "matrix": matrix,
        "rows": total,
        "accuracy": round(correct / total, 4) if total else None,
        "cells": [
            {
                "actual": a,
                "predicted": p,
                "count": len(items),
                "examples": items[:EXAMPLES_PER_CELL],
            }
            for (a, p), items in sorted(cells.items())
        ],
        "top_mistakes": mistakes[:TOP_MISTAKES],
    }
