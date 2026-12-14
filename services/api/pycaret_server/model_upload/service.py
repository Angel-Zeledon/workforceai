"""Bring a model trained elsewhere: check it, register it, serve it like a native one.

Flow: :func:`validate` stores the original under the quarantine prefix, checks it (ONNX
through the existing ONNX checks, everything else in the sandbox child) and keeps the
report on a :class:`ModelUpload` row; :func:`register` turns a validated upload into a
server-written Pipeline + RegisteredModelVersion (``source = "upload"``) that deploys,
logs, monitors and rolls back through the normal paths.

Security rules (also in the docs): the API process never unpickles or parses an uploaded
file; pickle-based uploads need ``models.upload_executable`` (workspace admins, plus the
roles in ``model_upload_executable_roles``) and can be switched off with
``PYCARET_MODEL_UPLOAD_PICKLE=off``; nothing is ever installed to load a file.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import pickle
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import (
    ModelUpload,
    Pipeline,
    RegisteredModel,
    RegisteredModelVersion,
    WorkspaceMember,
)
from pycaret_server.errors import ApiError
from pycaret_server.model_upload import formats, sandbox

_log = logging.getLogger(__name__)

#: The permission a pickle upload needs (see :data:`permissions.PERMISSIONS`).
UPLOAD_EXECUTABLE = "models.upload_executable"
#: Rows of the sample sent to the sandbox, and kept as the drift / test-panel reference.
SAMPLE_CHECK_ROWS = 200
SAMPLE_KEEP_ROWS = 500
_MAX_COLUMNS = 2_000
_MAX_CLASSES = 1_000
_slots = threading.BoundedSemaphore(2)


# ------------------------------------------------------------------ policy
def pickle_mode() -> str:
    return get_settings().model_upload_pickle


def require_servable(fmt: str) -> None:
    """A pickle-based model is only loaded (in its sandbox) while pickle uploads are on."""
    f = formats.FORMATS.get(fmt)
    if f is not None and f.executable and pickle_mode() == "off":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "model_upload_pickle_off",
            "Pickle and joblib models are switched off on this server.",
        )


def executable_roles() -> frozenset[str]:
    from pycaret_server.api.workspaces import ADMIN_ROLES

    extra = {r.strip() for r in (get_settings().model_upload_executable_roles or "").split(",") if r.strip()}
    return frozenset(ADMIN_ROLES) | frozenset(extra)


def can_upload_executable(db: Session, user: Any, workspace_id: str) -> bool:
    if getattr(user, "is_superuser", False):
        return True
    m = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user.id
        )
    )
    return m is not None and m.role in executable_roles()


def require_executable(db: Session, user: Any, workspace_id: str) -> None:
    require_servable(formats.PICKLE)
    if not can_upload_executable(db, user, workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "model_upload_executable_forbidden",
            "Pickle and joblib files run code when loaded, so uploading them needs a workspace "
            "admin (or a role the operator allowed).",
        )


# ------------------------------------------------------------------ caps
def _plan_limit(db: Session, workspace_id: str, field: str) -> int | None:
    from pycaret_server.billing.plans import _workspace_limits

    _plan, limits = _workspace_limits(db, workspace_id)
    value = getattr(limits, field, None) if limits is not None else None
    return int(value) if value is not None else None


def max_bytes(db: Session, workspace_id: str) -> int:
    cap = get_settings().model_upload_max_bytes
    plan = _plan_limit(db, workspace_id, "max_model_upload_bytes")
    return min(cap, plan) if plan is not None else cap


def per_day(db: Session, workspace_id: str) -> int:
    """Uploads (validations) per rolling day; 0 = no limit."""
    base = get_settings().model_upload_max_per_day
    plan = _plan_limit(db, workspace_id, "max_model_uploads_per_day")
    if plan is None:
        return base
    return plan if base == 0 else min(base, plan)


def uploads_today(db: Session, workspace_id: str) -> int:
    since = datetime.now(UTC) - timedelta(days=1)
    return int(
        db.scalar(
            select(func.count())
            .select_from(ModelUpload)
            .where(ModelUpload.workspace_id == workspace_id, ModelUpload.created_at >= since)
        )
        or 0
    )


def too_large(cap: int) -> ApiError:
    mb = max(1, cap // (1024 * 1024))
    return ApiError(
        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        "model_upload_too_large",
        f"The model file is larger than {mb} MB.",
        mb=mb,
    )


def check_caps(db: Session, workspace_id: str, size: int | None) -> None:
    cap = max_bytes(db, workspace_id)
    if size is not None and size > cap:
        raise too_large(cap)
    limit = per_day(db, workspace_id)
    if limit > 0 and uploads_today(db, workspace_id) >= limit:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "model_upload_limit_per_day",
            f"This workspace can import at most {limit} models a day.",
            max=limit,
            headers={"Retry-After": "3600"},
        )


# ------------------------------------------------------------------ sample data
def parse_sample(filename: str, data: bytes) -> tuple[list[str], list[list[Any]]]:
    """Columns and rows of a CSV or JSON sample (``[{...}, ...]`` or ``{"columns", "data"}``)."""
    import pandas as pd

    def bad() -> ApiError:
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "model_upload_sample_invalid",
            "The sample data could not be read. Send a CSV file with a header row, or JSON rows.",
        )

    text = data.lstrip()[:1]
    try:
        if filename.lower().endswith(".json") or text in (b"[", b"{"):
            obj = json.loads(data.decode("utf-8"))
            if isinstance(obj, dict) and isinstance(obj.get("columns"), list) and isinstance(obj.get("data"), list):
                df = pd.DataFrame(obj["data"][:SAMPLE_KEEP_ROWS], columns=[str(c) for c in obj["columns"]])
            elif isinstance(obj, list) and all(isinstance(r, dict) for r in obj[:SAMPLE_KEEP_ROWS]):
                df = pd.DataFrame.from_records(obj[:SAMPLE_KEEP_ROWS])
            else:
                raise bad()
        else:
            df = pd.read_csv(io.BytesIO(data), nrows=SAMPLE_KEEP_ROWS)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - any parse failure is the same answer
        raise bad() from exc
    if df.empty or len(df.columns) > _MAX_COLUMNS:
        raise bad()
    df.columns = [str(c)[:256] for c in df.columns]
    rows = df.astype(object).where(df.notna(), None).values.tolist()
    return list(df.columns), [[_json_safe(v) for v in r] for r in rows]


def _json_safe(v: Any) -> Any:
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):
        try:
            v = v.item()
        except (ValueError, AttributeError):
            v = str(v)
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


# ------------------------------------------------------------------ errors
_CHILD_ERRORS = {
    "missing_module": lambda d: ApiError(
        422,
        "model_upload_missing_module",
        f"The model needs the Python module {d!r}, which is not installed on this server. "
        "Nothing is installed automatically; ask the operator, or export the model to ONNX.",
        module=d,
    ),
    "global_not_allowed": lambda d: ApiError(
        422,
        "model_upload_code_not_allowed",
        f"The file refers to {d!r}, which a model file may not use. It was not run.",
        name=d,
    ),
    "operation_blocked": lambda d: ApiError(
        422,
        "model_upload_blocked",
        f"The file tried to do something a model never needs ({d}) and was stopped.",
        operation=d,
    ),
    "not_a_model": lambda d: ApiError(
        422, "model_upload_not_a_model", "The file holds an object without a predict method."
    ),
    "schema_required": lambda d: ApiError(
        422,
        "model_upload_schema_required",
        "The model does not record its input columns. Give the column names or a sample.",
    ),
    "sample_missing_columns": lambda d: ApiError(
        422,
        "model_upload_sample_missing_columns",
        f"The sample has no column for: {d}.",
        columns=d,
    ),
    "predict_failed": lambda d: ApiError(
        422,
        "model_upload_predict_failed",
        f"The model failed on the sample data ({d}).",
        error=d,
    ),
    "timeout": lambda d: ApiError(
        422, "model_upload_limits_exceeded", "Checking the model took more time or memory than allowed."
    ),
    "limits_exceeded": lambda d: ApiError(
        422, "model_upload_limits_exceeded", "Checking the model took more time or memory than allowed."
    ),
    "out_of_memory": lambda d: ApiError(
        422, "model_upload_limits_exceeded", "Checking the model took more time or memory than allowed."
    ),
    "sandbox_misconfigured": lambda d: ApiError(
        503,
        "model_upload_sandbox_unavailable",
        "The model sandbox cannot start on this server. Tell the operator.",
    ),
}


def child_error(exc: sandbox.SandboxFailure) -> ApiError:
    code = exc.code
    if code in ("read_blocked", "write_blocked", "library_blocked"):
        code, exc.detail = "operation_blocked", exc.code.replace("_blocked", "")
    make = _CHILD_ERRORS.get(code)
    if make is not None:
        return make(exc.detail[:120])
    return ApiError(
        422,
        "model_upload_load_failed",
        "The file could not be loaded as a model. Check that it was saved by a supported library.",
    )


# ------------------------------------------------------------------ storing
def store_original(workspace_id: str, fmt: formats.Format, data: bytes) -> str:
    """Put the original bytes under the quarantine prefix (no server loader may read it).

    The object store signs serialized keys (``artifact_integrity``), so pickle/joblib files get a sidecar.
    """
    from pycaret_server.agents.trust import UPLOAD_QUARANTINE_PREFIX
    from pycaret_server.storage import get_object_store

    key = f"{UPLOAD_QUARANTINE_PREFIX}/{workspace_id}/{uuid.uuid4().hex}/{fmt.stored_name}"
    return get_object_store().put_bytes(key, data)


def _drop(uri: str | None) -> None:
    if not uri:
        return
    from pycaret_server.storage import get_object_store

    try:
        get_object_store().delete(uri)
    except Exception:  # noqa: BLE001 - best effort
        _log.warning("could not delete %s", uri, exc_info=True)


# ------------------------------------------------------------------ checking
def _clean_list(values: Any, limit: int) -> list[Any] | None:
    if not isinstance(values, list) or not values:
        return None
    out = []
    for v in values[:limit]:
        v = _json_safe(v)
        out.append(v[:256] if isinstance(v, str) else v)
    return out


def _inspect_onnx(
    data: bytes, user: Any, declared: dict[str, Any], sample: tuple[list[str], list[list[Any]]] | None
) -> dict[str, Any]:
    """Check an ONNX upload through the existing ONNX path and describe it like the others."""
    from pycaret_server.tracking import onnx_check, onnx_model

    onnx_check.require_enabled()
    try:
        info = onnx_model.inspect_onnx(data, user_key=str(user.id))
    except onnx_model.OnnxUnavailable as exc:
        raise ApiError(503, "tracking_onnx_unavailable", "ONNX models cannot be registered on this server") from exc
    except onnx_model.OnnxRejected as exc:
        raise ApiError(
            422, "tracking_model_invalid", f"the ONNX file cannot be used as a model: {exc}", reason=str(exc)
        ) from exc
    columns = declared.get("columns") or (sample[0] if sample and info.single_tensor else None)
    if info.single_tensor:
        if not columns or (info.n_features is not None and len(columns) != info.n_features):
            if info.n_features:
                columns = [f"f{i}" for i in range(info.n_features)]
            else:
                raise ApiError(
                    422,
                    "model_upload_schema_required",
                    "The model does not record its input columns. Give the column names or a sample.",
                )
    else:
        columns = list(info.input_names)
    task = declared.get("task") or ("classification" if info.classifier else "regression")
    warnings: list[dict[str, Any]] = []
    if info.single_tensor and not declared.get("columns") and not sample:
        warnings.append({"code": "columns_generated", "params": {"count": len(columns)}})
    report: dict[str, Any] = {
        "framework": "onnx",
        "estimator": "ONNX graph",
        "task": task,
        "columns": list(columns),
        "dtypes": {i["name"]: i["type"] for i in info.inputs},
        "classes": declared.get("classes"),
        "has_proba": task == "classification",
        "pred_kind": "label",
        "versions": {"installed": {}, "file": {}},
        "warnings": warnings,
        "onnx": {"status": "original"},
        "network": "n/a",
    }
    model = onnx_model.build(data, info, columns if info.single_tensor else None, declared.get("classes"), task)
    import pandas as pd

    if sample:
        df = pd.DataFrame(sample[1][:SAMPLE_CHECK_ROWS], columns=sample[0])
        from_user = True
    else:
        df = pd.DataFrame({c: [0.0] * 3 for c in columns})
        from_user = False
        warnings.append({"code": "sample_zeros", "params": {}})
    try:
        pred = model.predict(df)
        out: dict[str, Any] = {"rows": len(df), "from_user": from_user, "pred": [_json_safe(v) for v in list(pred)[:5]]}
        if task == "classification":
            try:
                out["proba"] = [[float(x) for x in row] for row in model.predict_proba(df)[:5]]
            except Exception:  # noqa: BLE001
                report["has_proba"] = False
        report["sample"] = out
    except Exception as exc:  # noqa: BLE001 - a failure on the sample is reported, not raised
        if from_user:
            raise ApiError(
                422, "model_upload_predict_failed", f"The model failed on the sample data ({type(exc).__name__}).",
                error=type(exc).__name__,
            ) from exc
        warnings.append({"code": "sample_predict_failed", "params": {"error": type(exc).__name__}})
        report["sample"] = {"rows": len(df), "from_user": False}
    return report


def _validated_report(raw: dict[str, Any]) -> dict[str, Any]:
    """The child's answer is untrusted: keep known keys with bounded sizes only."""
    task = raw.get("task") if raw.get("task") in ("classification", "regression") else "regression"
    columns = [str(c)[:256] for c in (raw.get("columns") or [])][:_MAX_COLUMNS]
    sample = raw.get("sample") if isinstance(raw.get("sample"), dict) else {}
    warnings = []
    for w in (raw.get("warnings") or [])[:20]:
        if isinstance(w, dict) and isinstance(w.get("code"), str):
            params = w.get("params") if isinstance(w.get("params"), dict) else {}
            warnings.append(
                {"code": w["code"][:40], "params": {str(k)[:40]: _json_safe(v) for k, v in list(params.items())[:6]}}
            )
    versions = raw.get("versions") if isinstance(raw.get("versions"), dict) else {}
    return {
        "framework": str(raw.get("framework", ""))[:40],
        "estimator": str(raw.get("estimator", ""))[:120],
        "task": task,
        "columns": columns,
        "dtypes": {str(k)[:256]: str(v)[:40] for k, v in list((raw.get("dtypes") or {}).items())[:_MAX_COLUMNS]},
        "classes": _clean_list(raw.get("classes"), _MAX_CLASSES),
        "has_proba": bool(raw.get("has_proba")) and task == "classification",
        "pred_kind": "index" if raw.get("pred_kind") == "index" else "label",
        "versions": {
            k: {str(a)[:40]: str(b)[:40] for a, b in list((versions.get(k) or {}).items())[:20]}
            for k in ("installed", "file")
            if isinstance(versions.get(k) or {}, dict)
        },
        "sample": {
            "rows": int(sample.get("rows") or 0) if isinstance(sample.get("rows"), int) else 0,
            "from_user": bool(sample.get("from_user")),
            **({"pred": _clean_list(sample.get("pred"), 5) or []} if "pred" in sample else {}),
            **(
                {"proba": [[float(x) for x in r[:_MAX_CLASSES]] for r in sample["proba"][:5] if isinstance(r, list)]}
                if isinstance(sample.get("proba"), list)
                else {}
            ),
        },
        "warnings": warnings,
        "onnx": {"status": str((raw.get("onnx") or {}).get("status", "skipped"))[:20]},
        "network": str(raw.get("network", ""))[:20],
    }


def _inspect_sandboxed(
    data: bytes, fmt: formats.Format, declared: dict[str, Any], sample: tuple[list[str], list[list[Any]]] | None
) -> tuple[dict[str, Any], bytes | None]:
    request = {
        "columns": declared.get("columns") or [],
        "sample_columns": sample[0] if sample else [],
        "sample_rows": sample[1][:SAMPLE_CHECK_ROWS] if sample else [],
        "try_onnx": True,
    }
    try:
        raw, onnx_bytes = sandbox.inspect(data, fmt.key, fmt.stored_name, request)
    except sandbox.SandboxFailure as exc:
        raise child_error(exc) from exc
    report = _validated_report(raw)
    if declared.get("task") and declared["task"] != report["task"]:
        report["warnings"].append({"code": "task_differs", "params": {"detected": report["task"]}})
    if declared.get("classes") and report["pred_kind"] == "index":
        if len(declared["classes"]) == len(report["classes"] or []):
            report["classes"] = declared["classes"]
        else:
            report["warnings"].append({"code": "classes_ignored", "params": {"count": len(report["classes"] or [])}})
    return report, onnx_bytes


def _onnx_serving(report: dict[str, Any], onnx_bytes: bytes | None, user: Any) -> tuple[str, bytes | None]:
    """``("onnx", bytes)`` when the converted ONNX passes the ONNX checks; else ``("original", None)``."""
    if onnx_bytes is None:
        return "original", None
    from pycaret_server.tracking import onnx_model

    try:
        from pycaret_server.tracking import onnx_check

        onnx_check.require_enabled()
        onnx_model.inspect_onnx(onnx_bytes, user_key=str(user.id))
    except Exception:  # noqa: BLE001 - not served as ONNX; the original stays the model
        report["warnings"].append({"code": "onnx_not_used", "params": {}})
        report["onnx"]["status"] = "not_used"
        return "original", None
    report["warnings"].append({"code": "onnx_converted", "params": {}})
    return "onnx", onnx_bytes


def _declared(task: Any, columns: Any, classes: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if task is not None:
        if task not in ("classification", "regression"):
            raise ApiError(
                422, "model_upload_task_invalid", "The task must be classification or regression."
            )
        out["task"] = task
    cols = [str(c).strip()[:256] for c in (columns or []) if isinstance(c, (str, int)) and str(c).strip()]
    if cols:
        if len(set(cols)) != len(cols) or len(cols) > _MAX_COLUMNS:
            raise ApiError(
                422, "model_upload_columns_invalid", "Column names must be unique (at most 2000)."
            )
        out["columns"] = cols
    labels = _clean_list(classes, _MAX_CLASSES)
    if labels:
        out["classes"] = labels
    return out


def _run_checks(
    db: Session,
    user: Any,
    row: ModelUpload,
    data: bytes,
    declared: dict[str, Any],
    sample: tuple[list[str], list[list[Any]]] | None,
) -> None:
    fmt = formats.FORMATS[row.format]
    if not _slots.acquire(blocking=False):
        raise ApiError(
            429, "model_upload_busy", "Other models are being checked right now. Try again shortly.",
            headers={"Retry-After": "5"},
        )
    try:
        if fmt.key == formats.ONNX:
            report, served, onnx_bytes = _inspect_onnx(data, user, declared, sample), "original", None
        else:
            report, converted = _inspect_sandboxed(data, fmt, declared, sample)
            served, onnx_bytes = _onnx_serving(report, converted, user)
    finally:
        _slots.release()
    if fmt.executable:
        report["warnings"].insert(0, {"code": "pickle_runs_code", "params": {}})
    report["format"] = fmt.key
    report["executable"] = fmt.executable
    report["served_format"] = served
    report["declared"] = declared
    old_onnx = row.onnx_uri
    row.onnx_uri = None
    if onnx_bytes is not None:
        from pycaret_server.storage import get_object_store

        row.onnx_uri = get_object_store().put_bytes(
            f"model-uploads/{row.workspace_id}/{uuid.uuid4().hex}/converted.onnx", onnx_bytes
        )
    if old_onnx and old_onnx != row.onnx_uri:
        _drop(old_onnx)
    row.report = report
    row.status = "validated"
    row.error_code = None
    if sample:
        row.sample = {"columns": sample[0], "rows": sample[1][:SAMPLE_KEEP_ROWS]}


def validate(
    db: Session,
    user: Any,
    workspace_id: str,
    *,
    filename: str,
    data: bytes,
    sample: tuple[list[str], list[list[Any]]] | None,
    task: Any = None,
    columns: Any = None,
    classes: Any = None,
) -> ModelUpload:
    """Store and check one upload; a refusal is recorded (status ``failed``) and raised."""
    fmt = formats.detect(filename, data[:16])
    if fmt.executable:
        require_executable(db, user, workspace_id)
    if not formats.library_installed(fmt):
        raise ApiError(
            422,
            "model_upload_missing_module",
            f"The model needs the Python module {fmt.library!r}, which is not installed on this "
            "server. Nothing is installed automatically; ask the operator, or export the model to ONNX.",
            module=fmt.library,
        )
    check_caps(db, workspace_id, len(data))
    from pycaret_server.billing.plans import check_storage_left

    check_storage_left(db, workspace_id, adding=len(data))
    declared = _declared(task, columns, classes)
    uri = store_original(workspace_id, fmt, data)
    row = ModelUpload(
        workspace_id=workspace_id,
        created_by=user.id,
        filename=(filename or "model")[:255],
        format=fmt.key,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        artifact_uri=uri,
        status="validated",
    )
    db.add(row)
    db.flush()
    try:
        _run_checks(db, user, row, data, declared, sample)
    except ApiError as exc:
        row.status = "failed"
        row.error_code = exc.code
        _drop(row.artifact_uri)  # a refused file is not kept (the row and its hash are)
        row.report = {"format": fmt.key, "executable": fmt.executable, "error": {"code": exc.code, "params": exc.params}}
        _audit(db, user, row, "model_upload.rejected")
        db.commit()
        raise
    _audit(db, user, row, "model_upload.validated")
    db.commit()
    db.refresh(row)
    return row


def recheck(db: Session, user: Any, row: ModelUpload, declared: dict[str, Any]) -> None:
    """Check a stored upload again with other declared task / columns / classes."""
    from pycaret_server.storage import get_object_store

    fmt = formats.FORMATS[row.format]
    if fmt.executable:
        require_executable(db, user, row.workspace_id)
    from pycaret_server.artifact_integrity import integrity

    try:
        data = integrity.read_verified(row.artifact_uri, get_object_store())
    except integrity.ArtifactIntegrityError:
        raise ApiError(409, "model_upload_changed", "The stored model file changed since it was uploaded.") from None
    if hashlib.sha256(data).hexdigest() != row.sha256:
        raise ApiError(409, "model_upload_changed", "The stored model file changed since it was uploaded.")
    sample = None
    if row.sample and row.sample.get("columns"):
        sample = (list(row.sample["columns"]), list(row.sample.get("rows") or []))
    _run_checks(db, user, row, data, declared, sample)


def _audit(db: Session, user: Any, row: ModelUpload, action: str) -> None:
    from pycaret_server.audit import record_event

    record_event(
        db,
        action,
        user_id=user.id,
        workspace_id=row.workspace_id,
        target_type="model_upload",
        target_id=row.id,
        payload={"format": row.format, "sha256": row.sha256, "size": row.size_bytes, "status": row.status},
    )


# ------------------------------------------------------------------ registering
def _served_model(row: ModelUpload, report: dict[str, Any]) -> Any:
    task = report["task"]
    classes = report.get("classes")
    if report.get("served_format") == "onnx" or row.format == formats.ONNX:
        from pycaret_server.storage import get_object_store
        from pycaret_server.tracking import onnx_check, onnx_model

        onnx_check.require_enabled()
        data = get_object_store().get_bytes(row.onnx_uri if row.format != formats.ONNX else row.artifact_uri)
        if row.format == formats.ONNX and hashlib.sha256(data).hexdigest() != row.sha256:
            raise ApiError(409, "model_upload_changed", "The stored model file changed since it was uploaded.")
        info = onnx_model.inspect_onnx(data)
        return onnx_model.build(data, info, report["columns"] if info.single_tensor else None, classes, task), "onnx"
    from pycaret_server.model_upload.wrapper import build

    fmt = formats.FORMATS[row.format]
    require_servable(fmt.key)
    return (
        build(
            artifact_uri=row.artifact_uri,
            sha256=row.sha256,
            fmt=fmt.key,
            stored_name=fmt.stored_name,
            columns=report["columns"],
            task=task,
            classes=classes,
            has_proba=bool(report.get("has_proba")),
            pred_kind=report.get("pred_kind", "label"),
        ),
        "upload",
    )


def register(
    db: Session,
    user: Any,
    row: ModelUpload,
    *,
    name: str,
    description: str | None,
    project_id: str | None = None,
) -> tuple[Pipeline, RegisteredModel, RegisteredModelVersion]:
    """Make the validated upload a deployable registry version (and its Pipeline)."""
    from pycaret_server.storage import get_object_store

    if row.status == "registered":
        raise ApiError(409, "model_upload_already_registered", "This upload is already registered.")
    if row.status != "validated" or not row.report:
        raise ApiError(409, "model_upload_not_validated", "This upload did not pass the checks.")
    fmt = formats.FORMATS[row.format]
    if fmt.executable:
        require_executable(db, user, row.workspace_id)
    report = row.report
    model, model_id = _served_model(row, report)
    blob = pickle.dumps(model)
    digest = hashlib.sha256(blob).hexdigest()
    from pycaret_server.billing.plans import check_storage_left

    check_storage_left(db, row.workspace_id, adding=len(blob))
    uri = get_object_store().put_bytes(f"model-uploads/{row.workspace_id}/{uuid.uuid4().hex}/model.pkl", blob)
    try:
        prior = db.scalar(
            select(Pipeline)
            .where(Pipeline.workspace_id == row.workspace_id, Pipeline.name == name)
            .order_by(Pipeline.version.desc())
            .limit(1)
        )
        tags = ["upload", row.format, report.get("framework") or row.format]
        params = {
            "source": "upload",
            "format": row.format,
            "framework": report.get("framework"),
            "estimator": report.get("estimator"),
            "served_format": report.get("served_format"),
            "upload_id": row.id,
        }
        pipe = Pipeline(
            workspace_id=row.workspace_id,
            name=name,
            description=description,
            tags=tags,
            model_id=model_id,
            origin_run_id=None,
            stored_path=uri,
            sha256=digest,
            params=params,
            family_id=(prior.family_id or prior.id) if prior else str(uuid.uuid4()),
            version=((prior.version or 1) + 1) if prior else 1,
            created_by=user.id,
        )
        db.add(pipe)
        db.flush()
        rm = db.scalar(
            select(RegisteredModel).where(
                RegisteredModel.workspace_id == row.workspace_id, RegisteredModel.name == name
            )
        )
        if rm is None:
            rm = RegisteredModel(
                workspace_id=row.workspace_id,
                project_id=project_id,
                name=name,
                description=description,
                tags=["upload"],
                created_by=user.id,
            )
            db.add(rm)
            db.flush()
        last = db.scalar(
            select(func.max(RegisteredModelVersion.version)).where(
                RegisteredModelVersion.registered_model_id == rm.id
            )
        )
        rmv = RegisteredModelVersion(
            registered_model_id=rm.id,
            version=int(last or 0) + 1,
            stored_path=uri,
            sha256=digest,
            size_bytes=row.size_bytes,
            params=params,
            metrics={},
            status="staging",
            promoted_by=user.id,
            promoted_at=datetime.now(UTC),
            notes=description,
            deployable=True,
            source="upload",
            kv_tags={
                "format": row.format,
                "framework": str(report.get("framework") or ""),
                "served_format": str(report.get("served_format") or ""),
                "task": report["task"],
                "upload_id": row.id,
            },
        )
        db.add(rmv)
        db.flush()
        from pycaret_server import validation

        if validation.may_become_current(
            db, workspace_id=row.workspace_id, version=rmv, actor_id=user.id, action="register", label=name
        ):
            rm.current_version_id = rmv.id
        row.status = "registered"
        row.pipeline_id = pipe.id
        row.registered_model_version_id = rmv.id
        _audit(db, user, row, "model_upload.registered")
        db.commit()
    except BaseException:
        db.rollback()
        _drop(uri)
        raise
    db.refresh(pipe)
    db.refresh(rm)
    db.refresh(rmv)
    try:
        from pycaret_server.api.connections import record_lineage

        record_lineage(
            db,
            workspace_id=row.workspace_id,
            source_kind="model_upload",
            source_id=row.id,
            target_kind="registered_model_version",
            target_id=rmv.id,
            relation="produced",
            metadata={"format": row.format, "pipeline_id": pipe.id},
        )
    except Exception:  # noqa: BLE001 - lineage is decorative
        pass
    return pipe, rm, rmv


def delete(db: Session, row: ModelUpload) -> None:
    if row.status == "registered":
        raise ApiError(
            409,
            "model_upload_registered",
            "This upload is a registered model version. Delete or archive the version instead.",
        )
    _drop(row.artifact_uri)
    _drop(row.onnx_uri)
    db.delete(row)
    db.commit()


# ------------------------------------------------------------------ lookups used by deploy / drift
def upload_for_version(db: Session, version_id: str | None) -> ModelUpload | None:
    if not version_id:
        return None
    return db.scalar(select(ModelUpload).where(ModelUpload.registered_model_version_id == version_id))


def upload_for_pipeline(db: Session, pipeline_id: str | None) -> ModelUpload | None:
    if not pipeline_id:
        return None
    return db.scalar(select(ModelUpload).where(ModelUpload.pipeline_id == pipeline_id))


def input_schema(row: ModelUpload) -> dict[str, Any]:
    """``{columns, sample_row, target}`` like a trained model's, from the upload's report / sample."""
    columns = list((row.report or {}).get("columns") or [])
    sample_row: dict[str, Any] = {c: 0 for c in columns}
    if row.sample and row.sample.get("rows"):
        first = dict(zip(row.sample.get("columns") or [], row.sample["rows"][0], strict=False))
        sample_row = {c: first.get(c) for c in columns}
    dtypes = (row.report or {}).get("dtypes") or {}
    return {
        "columns": [{"name": c, "dtype": str(dtypes.get(c, "float64"))} for c in columns],
        "sample_row": sample_row,
        "target": None,
    }


def reference(row: ModelUpload) -> dict[str, list[Any]] | None:
    """Feature columns of the upload's sample (the drift reference when logs are few)."""
    if not row.sample or not row.sample.get("rows"):
        return None
    cols = list(row.sample.get("columns") or [])
    keep = set((row.report or {}).get("columns") or cols)
    out: dict[str, list[Any]] = {c: [] for c in cols if c in keep}
    for r in row.sample["rows"]:
        for c, v in zip(cols, r, strict=False):
            if c in out:
                out[c].append(v)
    return out or None
