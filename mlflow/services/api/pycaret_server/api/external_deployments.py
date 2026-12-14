"""External deployments: monitor models served on the customer's own platform.

Management routes (user auth, workspace-scoped), all under ``/api/v1``:

- ``POST   /workspaces/{ws}/external-deployments``   register; key shown ONCE
- ``GET    /workspaces/{ws}/external-deployments``   list
- ``GET    /external-deployments/{id}``              detail
- ``DELETE /external-deployments/{id}``              delete (and its logs)
- ``POST   /external-deployments/{id}/rotate-key``   new key, old one dead at once
- ``DELETE /external-deployments/{id}/key``          revoke the key

Ingestion routes, authenticated ONLY by the deployment's scoped key in the
``X-PyCaret-Monitor-Key`` header (no user session):

- ``POST /external-deployments/{id}/predictions``  batch of <= 1000 records
- ``POST /external-deployments/{id}/actuals``     attach ground truth by request_id

Storage: every external deployment owns a hidden ``Deployment`` row
(``status="external"``). Ingested records become ``PredictionLog`` rows on that
deployment, so the existing monitoring metrics, drift checks and logs views
work unchanged (use ``deployment_id`` from the registration response there).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import secrets
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_trial_role, require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.account_limits import require_log_bytes
from pycaret_server.compliance import records as record_keeping
from pycaret_server.config import get_settings
from pycaret_server.db import (
    Deployment,
    ExternalDeployment,
    PredictionLog,
    Run,
    Trial,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.monitoring.predict_metrics import record_predict_metrics

router = APIRouter(tags=["external-deployments"])

PLATFORMS = (
    "docker",
    "aws-ecs",
    "aws-sagemaker",
    "azure-containerapps",
    "gcp-cloudrun",
    "kubernetes",
    "azure-ml",
    "gcp-vertex",
    "other",
)
MAX_RECORDS = 1000
_KEY_PREFIX = "pcm_"
_REQUEST_ID_MAX = 64
_TOO_LARGE = 413


# ----------------------------------------------------------------- key helpers


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _mint_key() -> tuple[str, str, str]:
    """Return ``(plaintext, display_prefix, sha256_hash)``."""
    plaintext = f"{_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    return plaintext, plaintext[:12], _hash(plaintext)


# ------------------------------------------------------------------ rate limit


class _TokenBucket:
    """In-process token bucket, one bucket per external deployment."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state: dict[str, tuple[float, float]] = {}  # key -> (tokens, last_ts)

    def take(self, key: str, cost: int, per_minute: int) -> float:
        """Consume ``cost`` tokens; return 0.0 on success else seconds to wait."""
        capacity = float(max(1, per_minute))
        cost_f = float(min(max(1, cost), int(capacity)))
        rate = capacity / 60.0
        now = time.monotonic()
        with self._lock:
            tokens, last = self._state.get(key, (capacity, now))
            tokens = min(capacity, tokens + (now - last) * rate)
            if tokens >= cost_f:
                self._state[key] = (tokens - cost_f, now)
                return 0.0
            self._state[key] = (tokens, now)
            return (cost_f - tokens) / rate

    def reset(self) -> None:
        with self._lock:
            self._state.clear()


_bucket = _TokenBucket()


def reset_rate_limits() -> None:
    """Clear all buckets (tests)."""
    _bucket.reset()


# --------------------------------------------------------------------- schemas


class ModelColumn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    dtype: str = Field(default="object", max_length=32)


class ModelRef(BaseModel):
    """A model that was never trained on this platform: where it came from and what it takes."""

    name: str = Field(min_length=1, max_length=128)
    version: str | None = Field(default=None, max_length=64)
    uri: str | None = Field(default=None, max_length=512)
    framework: str | None = Field(default=None, max_length=32)
    task: str | None = Field(default=None, max_length=32)
    target: str | None = Field(default=None, max_length=128)
    columns: list[ModelColumn] = Field(default_factory=list, max_length=2000)


class ExternalDeploymentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    # A platform trial, or a model reference (no trial needed): exactly one of the two.
    trial_id: str | None = None
    model_ref: ModelRef | None = None
    platform: str
    url: str | None = Field(default=None, max_length=1024)


def _monitor_url(request: Request, ext_id: str) -> str:
    base = (get_settings().public_url or str(request.base_url)).rstrip("/")
    return f"{base}/api/v1/external-deployments/{ext_id}/predictions"


def _serialise(
    ext: ExternalDeployment, dep: Deployment | None, request: Request | None = None
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": ext.id,
        "workspace_id": ext.workspace_id,
        "deployment_id": ext.deployment_id,
        "trial_id": ext.trial_id,
        "name": ext.name,
        "platform": ext.platform,
        "url": ext.url,
        "input_schema": ext.input_schema,
        "model_ref": ext.model_ref,
        "source": "reference" if ext.model_ref else "trial",
        "schema_validation": bool(ext.input_schema and ext.input_schema.get("columns")),
        "key_prefix": ext.key_prefix,
        "key_active": ext.key_hash is not None and ext.key_revoked_at is None,
        "key_rotated_at": ext.key_rotated_at.isoformat() if ext.key_rotated_at else None,
        "key_revoked_at": ext.key_revoked_at.isoformat() if ext.key_revoked_at else None,
        "last_ingest_at": ext.last_ingest_at.isoformat() if ext.last_ingest_at else None,
        "record_count": dep.inference_count if dep else 0,
        "created_at": ext.created_at.isoformat() if ext.created_at else None,
    }
    if request is not None:
        out["monitor_url"] = _monitor_url(request, ext.id)
    return out


def _get_for_user(
    db: Session, user: Any, ext_id: str, *, write: bool = False
) -> ExternalDeployment:
    ext = db.get(ExternalDeployment, ext_id)
    if ext is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "external_deployment_not_found",
            "external deployment not found",
        )
    if write:
        require_workspace_writer(user, db, ext.workspace_id)
    else:
        _require_access(user, db, ext.workspace_id)
    return ext


def _trial_input_schema(db: Session, trial: Trial) -> dict | None:
    if not trial.run_id:
        return None
    run = db.get(Run, trial.run_id)
    if run is None:
        return None
    try:
        from pycaret_server.api.runs import _input_schema_for_run

        schema = _input_schema_for_run(run, db)
    except Exception:  # noqa: BLE001 - dataset may be gone; validation is then skipped
        return None
    if not schema or not schema.get("columns"):
        return None
    return {"columns": schema["columns"], "target": schema.get("target")}


# ------------------------------------------------------------------ management


@router.post(
    "/workspaces/{workspace_id}/external-deployments",
    status_code=status.HTTP_201_CREATED,
)
def create_external_deployment(
    workspace_id: str,
    payload: ExternalDeploymentCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Register an externally hosted model and issue its ingestion key (once).

    Give the platform ``trial_id`` of the model, or a ``model_ref`` (name, version, uri, framework,
    input columns) for a model that was trained elsewhere; no platform trial is needed for the latter.
    """
    require_workspace_writer(user, db, workspace_id)
    ext, plaintext = register(
        db,
        user=user,
        workspace_id=workspace_id,
        name=payload.name,
        platform=payload.platform,
        url=payload.url,
        trial_id=payload.trial_id,
        model_ref=payload.model_ref.model_dump() if payload.model_ref is not None else None,
    )
    dep = db.get(Deployment, ext.deployment_id)
    return {**_serialise(ext, dep, request), "key": plaintext}


def register(
    db: Session,
    *,
    user: Any,
    workspace_id: str,
    name: str,
    platform: str,
    url: str | None,
    trial_id: str | None,
    model_ref: dict | None,
) -> tuple[ExternalDeployment, str]:
    """Create the registration, its hidden deployment and the key (shared with the deploy targets)."""
    if platform not in PLATFORMS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "platform_must_be_one_of_platforms",
            f"platform must be one of {', '.join(PLATFORMS)}",
            platforms=", ".join(PLATFORMS),
        )
    if bool(trial_id) == bool(model_ref):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "external_deployment_model_required",
            "give either a trial_id or a model_ref (not both)",
        )
    trial = None
    schema = None
    if trial_id:
        trial = db.get(Trial, trial_id)
        if trial is None or trial.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_404_NOT_FOUND,
                "trial_not_found_in_this_workspace",
                "trial not found in this workspace",
            )
        # Registering a project's model for external serving is a write on that project.
        require_trial_role(db, user, trial.id, "editor")
        schema = _trial_input_schema(db, trial)
    elif model_ref and model_ref.get("columns"):
        schema = {
            "columns": [{"name": c["name"], "dtype": c.get("dtype") or "object"} for c in model_ref["columns"]],
            "target": model_ref.get("target"),
        }

    dep = Deployment(
        workspace_id=workspace_id,
        # No pipeline_id: the hidden row only stores monitoring data, and a
        # pipeline FK would block deleting the pipeline.
        trial_id=trial.id if trial is not None else None,
        run_id=trial.run_id if trial is not None else None,
        endpoint_slug=f"ext-{uuid.uuid4().hex}",
        status="external",
        auth_mode="api-key",
        created_by=user.id,
    )
    db.add(dep)
    db.flush()

    plaintext, prefix, key_hash = _mint_key()
    ext = ExternalDeployment(
        workspace_id=workspace_id,
        deployment_id=dep.id,
        trial_id=trial.id if trial is not None else None,
        name=name,
        platform=platform,
        url=url,
        input_schema=schema,
        model_ref=model_ref,
        key_hash=key_hash,
        key_prefix=prefix,
        created_by=user.id,
    )
    db.add(ext)
    db.commit()
    db.refresh(ext)
    return ext, plaintext


@router.get("/workspaces/{workspace_id}/external-deployments")
def list_external_deployments(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(ExternalDeployment)
        .where(ExternalDeployment.workspace_id == workspace_id)
        .order_by(ExternalDeployment.created_at.desc())
    ).all()
    return [_serialise(e, db.get(Deployment, e.deployment_id), request) for e in rows]


@router.get("/external-deployments/{external_id}")
def get_external_deployment(
    external_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    ext = _get_for_user(db, user, external_id)
    return _serialise(ext, db.get(Deployment, ext.deployment_id), request)


@router.delete("/external-deployments/{external_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_external_deployment(
    external_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Delete the registration, its hidden deployment and every ingested log."""
    ext = _get_for_user(db, user, external_id, write=True)
    dep = db.get(Deployment, ext.deployment_id)
    db.delete(ext)
    if dep is not None:
        db.delete(dep)
    db.commit()


@router.post("/external-deployments/{external_id}/rotate-key")
def rotate_key(
    external_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Issue a new key; the previous one stops working immediately."""
    ext = _get_for_user(db, user, external_id, write=True)
    plaintext, prefix, key_hash = _mint_key()
    ext.key_hash = key_hash
    ext.key_prefix = prefix
    ext.key_rotated_at = datetime.now(UTC)
    ext.key_revoked_at = None
    db.commit()
    return {**_serialise(ext, db.get(Deployment, ext.deployment_id), request), "key": plaintext}


@router.delete("/external-deployments/{external_id}/key", status_code=status.HTTP_204_NO_CONTENT)
def revoke_key(
    external_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Revoke the key. Ingestion returns 401 until a new key is rotated in."""
    ext = _get_for_user(db, user, external_id, write=True)
    ext.key_hash = None
    ext.key_revoked_at = datetime.now(UTC)
    db.commit()


# ------------------------------------------------------------------- ingestion


def _ingest_auth(
    external_id: str,
    db: Annotated[Session, Depends(get_db)],
    x_pycaret_monitor_key: Annotated[str | None, Header()] = None,
) -> ExternalDeployment:
    """Authenticate the scoped key against THIS external deployment only."""
    ext = db.get(ExternalDeployment, external_id)
    supplied = _hash(x_pycaret_monitor_key or "")
    # Always compare something so unknown ids / revoked keys cost the same.
    expected = ext.key_hash if ext is not None and ext.key_hash else "0" * 64
    ok = hmac.compare_digest(supplied, expected)
    if ext is None or not x_pycaret_monitor_key or ext.key_hash is None or not ok:
        raise ApiError(
            status.HTTP_401_UNAUTHORIZED,
            "invalid_or_revoked_monitor_key",
            "invalid or revoked monitor key",
            headers={"WWW-Authenticate": "MonitorKey"},
        )
    return ext


IngestAuth = Annotated[ExternalDeployment, Depends(_ingest_auth)]


async def _json_body(request: Request) -> Any:
    """Read + parse the body (async: this is the only awaiting part).

    ``IngestBodyLimitMiddleware`` already rejects oversize bodies before they
    are buffered; the check here is defence in depth.
    """
    limit = get_settings().monitor_ingest_max_body_bytes
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise ApiError(
            _TOO_LARGE, "body_exceeds_limit_bytes", f"body exceeds {limit} bytes", limit=limit
        )
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise ApiError(
                _TOO_LARGE, "body_exceeds_limit_bytes", f"body exceeds {limit} bytes", limit=limit
            )
    try:
        return json.loads(bytes(body))
    except (ValueError, UnicodeDecodeError):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "body_must_be_valid_json", "body must be valid JSON"
        ) from None


JsonBody = Annotated[Any, Depends(_json_body)]


def _records_from(body: Any) -> list[Any]:
    records = body.get("records") if isinstance(body, dict) else None
    if not isinstance(records, list) or not records:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "body_must_be_records_non_empty",
            "body must be {'records': [non-empty]}",
        )
    if len(records) > MAX_RECORDS:
        raise ApiError(
            _TOO_LARGE,
            "at_most_max_records_records_per_request",
            f"at most {MAX_RECORDS} records per request",
            max_records=MAX_RECORDS,
        )
    return records


def _rate_limit(ext: ExternalDeployment, n: int) -> None:
    wait = _bucket.take(ext.id, n, get_settings().monitor_ingest_records_per_minute)
    if wait > 0:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "ingestion_rate_limit_exceeded",
            "ingestion rate limit exceeded",
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )


def _parse_timestamp(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp must be an ISO-8601 string")
    try:
        ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"invalid timestamp {value!r}") from None
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def _has_nonfinite(value: Any) -> bool:
    """True if ``value`` contains NaN / +-Infinity (not storable as strict JSON)."""
    if isinstance(value, float):
        return not math.isfinite(value)
    if isinstance(value, dict):
        return any(_has_nonfinite(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_nonfinite(v) for v in value)
    return False


_FUTURE_SKEW = timedelta(minutes=5)


def _validate_record(
    rec: Any, columns: set[str] | None, max_age: timedelta
) -> tuple[dict | None, list[str]]:
    """Return ``(clean_record, errors)``; ``clean_record`` is None when invalid."""
    if not isinstance(rec, dict):
        return None, ["record must be an object"]
    errors: list[str] = []
    features = rec.get("features")
    if not isinstance(features, dict) or not features:
        errors.append("features must be a non-empty object")
    elif columns is not None:
        missing = sorted(columns - set(features))
        extra = sorted(set(features) - columns)
        if missing:
            errors.append(f"missing columns: {', '.join(missing)}")
        if extra:
            errors.append(f"unexpected columns: {', '.join(extra)}")
    if rec.get("prediction") is None:
        errors.append("prediction is required")
    probs = rec.get("probabilities")
    if probs is not None and not isinstance(probs, (dict, list)):
        errors.append("probabilities must be an object or a list")
    rid = rec.get("request_id")
    if rid is not None and (not isinstance(rid, str) or not 0 < len(rid) <= _REQUEST_ID_MAX):
        errors.append(f"request_id must be a string of 1-{_REQUEST_ID_MAX} characters")
    for field in ("features", "prediction", "probabilities", "actual"):
        if _has_nonfinite(rec.get(field)):
            errors.append(f"{field} contains a non-finite number (NaN/Infinity); send null")
    now = datetime.now(UTC)
    ts = now
    if rec.get("timestamp") is not None:
        try:
            ts = _parse_timestamp(rec["timestamp"])
        except ValueError as exc:
            errors.append(str(exc))
        else:
            if ts > now + _FUTURE_SKEW:
                errors.append("timestamp is more than 5 minutes in the future")
            elif ts < now - max_age:
                errors.append(f"timestamp is older than {max_age.days} days")
    if errors:
        return None, errors
    return {
        "features": features,
        "prediction": rec["prediction"],
        "probabilities": probs,
        "actual": rec.get("actual"),
        "request_id": rid or uuid.uuid4().hex,
        "timestamp": ts,
    }, []


@router.post("/external-deployments/{external_id}/predictions")
def ingest_predictions(
    ext: IngestAuth,
    body: JsonBody,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Ingest up to 1000 ``{features, prediction, probabilities?, actual?,
    timestamp?, request_id?}`` records. Valid ones are stored; invalid ones are
    reported per index. Re-sent ``request_id`` values are ignored (idempotent)."""
    records = _records_from(body)
    _rate_limit(ext, len(records))
    require_log_bytes(db, ext.workspace_id, len(json.dumps(records, default=str)))

    schema = ext.input_schema or {}
    cols = [c["name"] for c in schema.get("columns", []) if isinstance(c, dict) and "name" in c]
    columns = set(cols) if cols else None

    max_age = timedelta(days=get_settings().monitor_ingest_max_age_days)
    clean: list[dict] = []
    errors: list[dict] = []
    for i, rec in enumerate(records):
        c, errs = _validate_record(rec, columns, max_age)
        if c is None:
            errors.append({"index": i, "errors": errs})
        else:
            clean.append(c)

    ids = [c["request_id"] for c in clean]
    seen: set[str] = set()
    if ids:
        seen = set(
            db.scalars(
                select(PredictionLog.request_id).where(
                    PredictionLog.deployment_id == ext.deployment_id,
                    PredictionLog.request_id.in_(ids),
                )
            )
        )
    duplicates = 0
    accepted = 0
    keep = record_keeping.settings_for(db, ext.deployment_id)
    for c in clean:
        if c["request_id"] in seen:
            duplicates += 1
            continue
        seen.add(c["request_id"])
        meta: dict[str, Any] = {"source": "external"}
        if c["probabilities"] is not None:
            meta["probabilities"] = c["probabilities"]
        if c["actual"] is not None:
            meta["actual"] = c["actual"]
        db.add(
            PredictionLog(
                deployment_id=ext.deployment_id,
                workspace_id=ext.workspace_id,
                request_id=c["request_id"],
                n_rows=1,
                latency_ms=None,
                status="ok",
                request_sample=(
                    None
                    if keep is not None and not keep.rk_inputs
                    else record_keeping.mask_rows(
                        [c["features"]], keep.rk_masked_columns if keep else None
                    )
                ),
                response_sample=(
                    None if keep is not None and not keep.rk_outputs else [c["prediction"]]
                ),
                meta=meta,
                user_id=None,
                created_at=c["timestamp"],
            )
        )
        accepted += 1

    now = datetime.now(UTC)
    if accepted:
        dep = db.get(Deployment, ext.deployment_id)
        if dep is not None:
            dep.inference_count += accepted
            dep.last_inference_at = now
            record_predict_metrics(
                db,
                deployment=dep,
                latency_ms=None,
                n_rows=accepted,
                p50=None,
                p95=None,
                is_error=False,
            )
    ext.last_ingest_at = now
    db.commit()
    return {
        "accepted": accepted,
        "rejected": len(errors),
        "duplicates": duplicates,
        "errors": errors,
    }


@router.post("/external-deployments/{external_id}/actuals")
def ingest_actuals(
    ext: IngestAuth,
    body: JsonBody,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Attach ground truth: ``{"records": [{"request_id": ..., "actual": ...}]}``."""
    records = _records_from(body)
    _rate_limit(ext, len(records))

    wanted: dict[str, Any] = {}
    errors: list[dict] = []
    for i, rec in enumerate(records):
        rid = rec.get("request_id") if isinstance(rec, dict) else None
        if not isinstance(rid, str) or not rid or rec.get("actual") is None:
            errors.append({"index": i, "errors": ["request_id and actual are required"]})
        elif _has_nonfinite(rec["actual"]):
            errors.append({"index": i, "errors": ["actual contains a non-finite number"]})
        else:
            wanted[rid] = rec["actual"]

    updated = 0
    found: set[str] = set()
    if wanted:
        rows = db.scalars(
            select(PredictionLog).where(
                PredictionLog.deployment_id == ext.deployment_id,
                PredictionLog.request_id.in_(list(wanted)),
            )
        ).all()
        for row in rows:
            # Reassign: SQLAlchemy does not track in-place JSON mutation.
            row.meta = {**(row.meta or {}), "actual": wanted[row.request_id]}
            found.add(row.request_id)
            updated += 1
    ext.last_ingest_at = datetime.now(UTC)
    db.commit()
    return {
        "updated": updated,
        "not_found": sorted(set(wanted) - found),
        "rejected": len(errors),
        "errors": errors,
    }
