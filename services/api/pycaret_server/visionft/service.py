"""Vision fine-tuning jobs: validate the request, start the dltrain job, follow its progress.

Training is user-sized work on a GPU agent: it is a dltrain job (``pycaret_server.visionft.train_script``
on the agent), never a thread of the API server. The job's code folder is the user's dataset archive
(an uploaded training code bundle), so the agent needs nothing else. Progress and the final result
come back through the job's log lines (``@@VF``).
"""

from __future__ import annotations

import json
import re
import shlex
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.modelmetrics.models import VisionFinetune
from pycaret_server.visionft import catalog

PREFIX = "@@VF "
ORIGIN = "vision_ft"
MAX_ACTIVE = 2
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,127}$")

#: name -> (default, min, max, integer)
HYPER: dict[str, dict[str, tuple[float, float, float, bool]]] = {
    "classification": {
        "epochs": (5, 1, 50, True), "batch_size": (16, 1, 128, True), "learning_rate": (5e-5, 1e-6, 1e-1, False),
        "image_size": (224, 64, 512, True), "val_fraction": (0.2, 0.05, 0.5, False), "seed": (42, 0, 2**31 - 1, True),
    },
    "detection": {
        "epochs": (10, 1, 100, True), "batch_size": (4, 1, 32, True), "learning_rate": (1e-4, 1e-6, 1e-1, False),
        "image_size": (640, 128, 1024, True), "val_fraction": (0.2, 0.05, 0.5, False), "seed": (42, 0, 2**31 - 1, True),
    },
}


def _bad(code: str, message: str, status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT, **params: Any) -> ApiError:
    return ApiError(status_code, code, message, **params)


def not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "vision_finetune_not_found", "fine-tuning not found")


def clean_config(task: str, raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    out: dict[str, Any] = {}
    for name, (default, lo, hi, is_int) in HYPER[task].items():
        v = raw.get(name, default)
        if v is None:
            v = default
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not lo <= v <= hi:
            raise _bad("vision_ft_param_invalid", f"{name} must be a number between {lo} and {hi}", name=name, min=lo, max=hi)
        out[name] = int(v) if is_int else float(v)
    return out


def serialise(row: VisionFinetune, *, detail: bool = False) -> dict[str, Any]:
    m = catalog.get(row.base_model)
    out = {
        "id": row.id,
        "name": row.name,
        "task": row.task,
        "base_model": row.base_model,
        "base_model_name": m.name if m else row.base_model,
        "license": m.license if m else None,
        "weights_license": m.weights_license if m else None,
        "status": row.status,
        "training_job_id": row.training_job_id,
        "metrics": (row.result or {}).get("metrics"),
        "error_code": row.error_code,
        "error": row.error,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
    if detail:
        out.update(config=row.config, progress=row.progress or [], result=row.result)
    return out


def create(db: Session, user: Any, ws_id: str, body: Any) -> VisionFinetune:
    from pycaret_server.api.project_access import require_project_role
    from pycaret_server.db import TrainingCodeBundle
    from pycaret_server.dltrain import jobs

    if not isinstance(body, dict):
        raise _bad("vision_ft_invalid", "send a JSON object")
    project = require_project_role(db, user, str(body.get("project_id") or ""), "editor")
    if project.workspace_id != ws_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "project_not_found", "project not found")
    name = str(body.get("name") or "").strip()
    if not _NAME.match(name):
        raise _bad("vision_ft_name_invalid", "use 1 to 128 letters, digits, spaces, dots, dashes or underscores")
    task = body.get("task")
    if task not in catalog.TASKS:
        raise _bad("vision_ft_task_invalid", "the task must be classification or detection")
    model = catalog.get(str(body.get("base_model") or ""))
    if model is None or model.task != task:
        raise _bad("vision_ft_model_unknown", "unknown base model for this task", base_model=str(body.get("base_model"))[:60])
    if model.requires_ack and body.get("accept_weights_terms") is not True:
        raise _bad(
            "vision_weights_terms_required",
            "these pre-trained weights come with no licence of their own; confirm you checked their terms",
            status.HTTP_409_CONFLICT,
            model=model.slug,
        )
    bundle = db.get(TrainingCodeBundle, str(body.get("dataset_bundle_id") or ""))
    if bundle is None or bundle.workspace_id != ws_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "training_code_not_found", "uploaded code not found")
    active = db.scalar(
        select(func.count()).select_from(VisionFinetune).where(
            VisionFinetune.workspace_id == ws_id, VisionFinetune.status.in_(("queued", "running"))
        )
    )
    if int(active or 0) >= MAX_ACTIVE:
        raise _bad("vision_ft_limit", f"at most {MAX_ACTIVE} fine-tunings at a time", status.HTTP_409_CONFLICT, max=MAX_ACTIVE)
    config = clean_config(task, body.get("config"))

    row = VisionFinetune(
        workspace_id=ws_id, project_id=project.id, name=name, task=task, base_model=model.slug, status="queued",
        config=config, progress=[], created_by=getattr(user, "id", None),
    )
    db.add(row)
    db.flush()
    spec = {
        "job_id": row.id, "task": task, "source": model.source, "ref": model.ref, "weights": model.weights,
        "license": model.license, "config": config, "data_dir": ".",
    }
    command = shlex.join(["python", "-m", "pycaret_server.visionft.train_script", "--spec", json.dumps(spec, separators=(",", ":"))])
    job_body: dict[str, Any] = {
        "project_id": project.id,
        "name": f"vision-{row.id[:8]}",
        "source": {"kind": "upload", "bundle_id": bundle.id},
        "command": command,
        "env": {"HF_HUB_DISABLE_TELEMETRY": "1", "TOKENIZERS_PARALLELISM": "false"},
        "resources": {"gpu_count": 1 if body.get("use_gpu", True) else 0},
        "max_retries": 0,
        "timeout_minutes": int(min(max(int(body.get("timeout_minutes") or 240), 1), 24 * 60)),
    }
    if body.get("environment_id"):
        job_body["environment_id"] = str(body["environment_id"])
    if body.get("agent_id"):
        job_body["agent_ids"] = [str(body["agent_id"])]
    reg = str(body.get("register_name") or "").strip()
    if reg:
        job_body["register"] = {"name": reg, "description": f"{model.name}, fine-tuned for {task}"}
    try:
        job = jobs.submit(db, user, ws_id, job_body)
    except ApiError:
        db.rollback()
        raise
    s = dict(job.spec or {})
    s["origin"] = {"kind": ORIGIN, "id": row.id}
    job.spec = s
    row.training_job_id = job.id
    db.commit()
    db.refresh(row)
    return row


# --------------------------------------------------------------- job hooks


def log_listener(db: Session, job: Any, texts: list[str]) -> None:
    """``@@VF`` lines of a vision fine-tuning job: progress, then the result."""
    origin = (getattr(job, "spec", None) or {}).get("origin") or {}
    if origin.get("kind") != ORIGIN or not origin.get("id"):
        return
    row = db.get(VisionFinetune, str(origin["id"]))
    if row is None or row.status in ("succeeded", "failed"):
        return
    for text in texts:
        if not text.startswith(PREFIX):
            continue
        try:
            obj = json.loads(text[len(PREFIX):])
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        if "result" in obj and isinstance(obj["result"], dict):
            record_result(db, row, obj["result"])
        elif "progress" in obj:
            row.status = "running"
            row.progress = [*(row.progress or [])[-199:], obj["progress"]]
    db.flush()


def record_result(db: Session, row: VisionFinetune, result: dict[str, Any]) -> None:
    if result.get("error"):
        row.status = "failed"
        row.error_code = str(result.get("error_code") or "vision_ft_failed")[:64]
        row.error = str(result["error"])[:500]
        row.result = {k: v for k, v in result.items() if k != "error"}
    else:
        row.status = "succeeded"
        row.result = result
    db.flush()


def finish_listener(db: Session, job: Any) -> None:
    """A job that ended without its result line failed (or was cancelled)."""
    origin = (getattr(job, "spec", None) or {}).get("origin") or {}
    if origin.get("kind") != ORIGIN or not origin.get("id"):
        return
    row = db.get(VisionFinetune, str(origin["id"]))
    if row is None:
        return
    if row.status == "succeeded":
        if getattr(job, "package_id", None) and row.result is not None:
            row.result = {**row.result, "package_id": job.package_id}
            db.flush()
        return
    if row.status == "failed":
        return
    if job.status == "cancelled":
        row.status = "failed"
        row.error_code = "vision_ft_cancelled"
    else:
        row.status = "failed"
        row.error_code = "vision_ft_failed"
        row.error = str(job.error or "the job ended without a result")[:500]
    db.flush()
