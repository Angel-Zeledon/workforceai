"""Bring-your-own estimators: a scikit-learn compatible class from a dltrain environment, in the leaderboard.

The class is user code: the API server never imports it. A run that uses one must train on a compute
agent (the agent's interpreter has the environment's packages); the agent registers the class with
the engine (``add_estimator``) before the trial runs, so the trial is an ordinary ``create_model``
and its metrics land in the same leaderboard as every built-in model.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.modelmetrics.models import ByoEstimator

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
ENTRY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*:[A-Za-z_][A-Za-z0-9_]*$")
TASKS = ("classification", "regression")
PREFIX = "byo_"
MAX_PER_WORKSPACE = 20
MAX_PER_RUN = 5
MAX_PARAMS = 30
MAX_GRID_VALUES = 12


def _bad(code: str, message: str, status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT, **params: Any) -> ApiError:
    return ApiError(status_code, code, message, **params)


def not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "byo_estimator_not_found", "estimator not found")


def model_id(row: ByoEstimator | dict[str, Any]) -> str:
    return PREFIX + str(row["name"] if isinstance(row, dict) else row.name)


def get_estimator(db: Session, ws_id: str, est_id: str) -> ByoEstimator:
    row = db.get(ByoEstimator, est_id)
    if row is None or row.workspace_id != ws_id:
        raise not_found()
    return row


def _scalar(v: Any) -> bool:
    return v is None or isinstance(v, (bool, int, float, str))


def _params(raw: Any, field: str) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > MAX_PARAMS:
        raise _bad("byo_estimator_params_invalid", f"{field} is an object with at most {MAX_PARAMS} entries", field=field)
    out: dict[str, Any] = {}
    for k, v in raw.items():
        key = str(k)
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$", key):
            raise _bad("byo_estimator_params_invalid", f"{key!r} is not a valid parameter name", field=field)
        if field == "tune_grid":
            if not isinstance(v, list) or not v or len(v) > MAX_GRID_VALUES or not all(_scalar(x) for x in v):
                raise _bad("byo_estimator_params_invalid", f"{key} needs a short list of values", field=field)
        elif not _scalar(v) or (isinstance(v, str) and len(v) > 200):
            raise _bad("byo_estimator_params_invalid", f"{key} must be a number, text, true/false or null", field=field)
        out[key] = v
    return out


def clean_input(body: Any, current: ByoEstimator | None = None) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise _bad("byo_estimator_invalid", "send a JSON object")
    out: dict[str, Any] = {}
    if current is None:
        name = str(body.get("name") or "")
        if not NAME_RE.match(name):
            raise _bad("byo_estimator_name_invalid", "a name is lowercase letters, digits and _ (max 32), starting with a letter")
        out["name"] = name
    task = body.get("task", current.task if current else None)
    if task not in TASKS:
        raise _bad("byo_estimator_task_invalid", "the task must be classification or regression")
    out["task"] = task
    entry = str(body.get("entrypoint", current.entrypoint if current else "") or "").strip()
    if not ENTRY_RE.match(entry) or len(entry) > 200:
        raise _bad("byo_estimator_entrypoint_invalid", "the entry point is package.module:ClassName")
    out["entrypoint"] = entry
    for key, limit in (("display_name", 80), ("description", 400)):
        if key in body or current is None:
            v = body.get(key)
            out[key] = str(v).strip()[:limit] if v else None
    for key in ("environment_id", "package_id"):
        if key in body or current is None:
            v = body.get(key)
            out[key] = str(v) if v else None
    if "default_params" in body or current is None:
        out["default_params"] = _params(body.get("default_params"), "default_params")
    if "tune_grid" in body or current is None:
        out["tune_grid"] = _params(body.get("tune_grid"), "tune_grid")
    return out


def _check_refs(db: Session, ws_id: str, fields: dict[str, Any]) -> None:
    from pycaret_server.db import ModelPackage, TrainingEnvironment

    env = fields.get("environment_id")
    if env:
        row = db.get(TrainingEnvironment, env)
        if row is None or row.workspace_id != ws_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "training_environment_not_found", "environment version not found")
    pkg = fields.get("package_id")
    if pkg:
        prow = db.get(ModelPackage, pkg)
        if prow is None or prow.workspace_id != ws_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "model_package_not_found", "model package not found")


def serialise(e: ByoEstimator) -> dict[str, Any]:
    return {
        "id": e.id,
        "name": e.name,
        "model_id": model_id(e),
        "display_name": e.display_name or e.name,
        "description": e.description,
        "task": e.task,
        "entrypoint": e.entrypoint,
        "environment_id": e.environment_id,
        "package_id": e.package_id,
        "default_params": dict(e.default_params or {}),
        "tune_grid": dict(e.tune_grid or {}),
        "runs_on": "agent",
        "last_check": e.last_check,
        "archived": e.archived_at is not None,
        "created_at": e.created_at.isoformat() if e.created_at else None,
        "updated_at": e.updated_at.isoformat() if e.updated_at else None,
    }


def create(db: Session, user: Any, ws_id: str, body: Any) -> ByoEstimator:
    fields = clean_input(body)
    _check_refs(db, ws_id, fields)
    live = db.scalar(
        select(func.count()).select_from(ByoEstimator).where(ByoEstimator.workspace_id == ws_id, ByoEstimator.archived_at.is_(None))
    )
    if int(live or 0) >= MAX_PER_WORKSPACE:
        raise _bad("byo_estimator_limit", f"at most {MAX_PER_WORKSPACE} estimators", status.HTTP_409_CONFLICT, max=MAX_PER_WORKSPACE)
    if db.scalar(select(ByoEstimator.id).where(ByoEstimator.workspace_id == ws_id, ByoEstimator.name == fields["name"])):
        raise _bad("byo_estimator_exists", "an estimator with this name already exists", status.HTTP_409_CONFLICT, name=fields["name"])
    row = ByoEstimator(workspace_id=ws_id, created_by=getattr(user, "id", None), **fields)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update(db: Session, row: ByoEstimator, body: Any) -> ByoEstimator:
    body = {k: v for k, v in (body or {}).items() if k != "name"} if isinstance(body, dict) else body
    fields = clean_input(body, current=row)
    _check_refs(db, row.workspace_id, fields)
    for k, v in fields.items():
        setattr(row, k, v)
    row.last_check = None
    row.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(row)
    return row


def archive(db: Session, row: ByoEstimator) -> None:
    row.archived_at = datetime.now(UTC)
    db.commit()


def freeze_for_run(db: Session, ws_id: str, ids: Any, task: str, *, on_agent: bool) -> list[dict[str, Any]]:
    """The estimators a run trains, copied into its snapshot. They need a compute agent."""
    if ids is None:
        return []
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise _bad("byo_estimator_invalid", "custom_estimators is a list of estimator ids")
    if len(ids) > MAX_PER_RUN:
        raise _bad("byo_estimator_run_limit", f"a run can use at most {MAX_PER_RUN} estimators", max=MAX_PER_RUN)
    out: list[dict[str, Any]] = []
    for eid in dict.fromkeys(ids):
        row = get_estimator(db, ws_id, eid)
        if row.archived_at is not None:
            raise _bad("byo_estimator_archived", f"{row.name} is archived", status.HTTP_409_CONFLICT, name=row.name)
        if row.task != task:
            raise _bad("byo_estimator_task_mismatch", f"{row.name} is a {row.task} estimator", name=row.name, task=row.task)
        if not on_agent:
            raise _bad(
                "byo_estimator_needs_agent",
                f"{row.name} is your own code: train on a compute agent",
                status.HTTP_409_CONFLICT,
                name=row.name,
            )
        env_spec = None
        if row.environment_id:
            from pycaret_server.dltrain.environments import get_env

            env = get_env(db, row.environment_id, ws_id)
            env_spec = {"kind": env.kind, "spec": env.spec, "spec_hash": env.spec_hash, "name": env.name, "version": env.version}
        out.append(
            {
                "environment": env_spec,
                "id": row.id,
                "name": row.name,
                "model_id": model_id(row),
                "display_name": row.display_name or row.name,
                "task": row.task,
                "entrypoint": row.entrypoint,
                "environment_id": row.environment_id,
                "default_params": dict(row.default_params or {}),
                "tune_grid": {k: list(v) for k, v in (row.tune_grid or {}).items()},
            }
        )
    return out


def register_on_experiment(exp: Any, defs: list[dict[str, Any]] | None, *, on_agent: bool) -> list[str]:
    """Import each class (agent only) and register it with the engine; returns the model ids added."""
    import importlib

    added: list[str] = []
    seen_env: set[str] = set()
    for d in defs or []:
        if not on_agent:
            raise _bad("byo_estimator_needs_agent", f"{d['name']} is your own code: train on a compute agent", status.HTTP_409_CONFLICT, name=d["name"])
        if d.get("environment") and d["environment"].get("spec_hash") not in seen_env:
            seen_env.add(d["environment"].get("spec_hash"))
            add_environment_to_path(d["environment"])
        module, cls_name = str(d["entrypoint"]).split(":", 1)
        cls = getattr(importlib.import_module(module), cls_name)
        exp.add_estimator(
            d["model_id"], d.get("display_name") or d["name"], cls, args=d.get("default_params"), tune_grid=d.get("tune_grid")
        )
        added.append(d["model_id"])
    return added


def add_environment_to_path(env: dict[str, Any]) -> str:
    """Build (or reuse, cached by spec hash) the estimator's dltrain environment on this agent and put its
    site-packages on ``sys.path`` so the class imports. Reuses the dltrain environment builder; the trial
    itself keeps running in the agent process (the environment supplies the packages)."""
    import subprocess
    import sys

    from pycaret_server.agents.train_exec import prepare_environment

    if env.get("kind") == "image":
        raise _bad("byo_estimator_environment_unsupported", "image environments cannot be used for AutoML trials")
    info = prepare_environment(env, lambda line: None)
    out = subprocess.run(
        [info["python"], "-c", "import sysconfig;print(sysconfig.get_paths()['purelib'])"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    if out and out not in sys.path:
        sys.path.append(out)  # after the agent's own packages: the engine's versions keep priority
    return out
