"""Reproducibility: what a run was trained on, with and where; run it again and compare.

  GET  /runs/{id}/repro               immutable provenance of the run and each trial, with warnings
  POST /runs/{id}/repro               log provenance for a run of your own code (written once)
  GET  /runs/{id}/environment         the environment as requirements.txt, conda environment.yml or JSON
  POST /runs/{id}/reproduce           run it again with the same inputs; compares the metrics
  GET  /runs/{id}/reproductions       the reproductions of a run
  GET  /reproductions/{id}            one reproduction, with its comparison report once finished

Provenance is recorded by the platform at dispatch and when each trial starts; nothing here edits
it. A reproduction trains again with the run's own snapshot (same data, same pipeline, same
seeds) on the workers of today, and the report says whether the metrics agree within a tolerance
and, if not, what differs (environment, data, determinism warnings).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_run_role
from pycaret_server.api.schemas import RunCreate
from pycaret_server.auth import CurrentUser
from pycaret_server.costs.limits import check_reproduction_quota
from pycaret_server.db import ReproRecord, Run, RunReproduction, get_db
from pycaret_server.errors import ApiError
from pycaret_server.repro import compare as cmp
from pycaret_server.repro import lock, service

router = APIRouter(tags=["reproducibility"])

_NOT_REPRODUCIBLE_PLANS = ("setup",)


class ReproLogBody(BaseModel):
    """Provenance a client reports for a run of its own code."""

    git_commit: str | None = Field(default=None, max_length=64)
    git_dirty: bool | None = None
    git_repo: str | None = Field(default=None, max_length=300)
    data_hash: str | None = Field(default=None, max_length=64, description="sha256 of the training data.")
    data_ref: dict[str, Any] | None = Field(
        default=None, description="Where the data came from: kind, query / table / url, snapshot id."
    )
    packages: list[str] | None = Field(
        default=None, max_length=5000, description="pip freeze lines (name==version)."
    )
    python_version: str | None = Field(default=None, max_length=32)
    platform: str | None = Field(default=None, max_length=160)
    image_digest: str | None = Field(default=None, max_length=100)
    seeds: dict[str, Any] | None = None
    hardware: dict[str, Any] | None = None


class ReproduceBody(BaseModel):
    rtol: float = Field(default=cmp.DEFAULT_RTOL, ge=0.0, le=1.0, description="Relative tolerance.")
    atol: float = Field(default=cmp.DEFAULT_ATOL, ge=0.0, le=1e6, description="Absolute tolerance.")
    allow_data_change: bool = Field(
        default=False,
        description="Run even though the data no longer matches the hash the run trained on.",
    )


def _reproduction_dict(db: Session, rep: RunReproduction) -> dict[str, Any]:
    return {
        "id": rep.id,
        "source_run_id": rep.source_run_id,
        "new_run_id": rep.new_run_id,
        "status": rep.status,
        "rtol": rep.rtol,
        "atol": rep.atol,
        "request_info": rep.request_info or {},
        "report": rep.report,
        "created_at": rep.created_at,
        "completed_at": rep.completed_at,
        "created_by": rep.created_by,
    }


@router.get("/runs/{run_id}/repro")
def get_run_repro(
    run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Immutable provenance of a run: data hash and version, spec, code, environment, seeds, hardware."""
    require_run_role(db, user, run_id, "viewer")
    return service.run_repro(db, run_id)


@router.post("/runs/{run_id}/repro", status_code=status.HTTP_201_CREATED)
def log_run_repro(
    run_id: str,
    body: ReproLogBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Log provenance for a run of your own code (git commit, dirty flag, environment, data hash).

    Written once: a run that already has its record answers 409.
    """
    run, _e, project = require_run_role(db, user, run_id, "editor")
    rec = service.record_client(
        db,
        run,
        workspace_id=project.workspace_id,
        user_id=user.id,
        git_commit=body.git_commit,
        git_dirty=body.git_dirty,
        git_repo=body.git_repo,
        data_hash=body.data_hash.lower() if body.data_hash else None,
        data_ref=_small(body.data_ref),
        packages=body.packages,
        python_version=body.python_version,
        platform_name=body.platform,
        image_digest=body.image_digest,
        seeds=_small(body.seeds),
        hardware=_small(body.hardware),
        snapshot_for_warnings=run.snapshot,
    )
    return service.record_dict(db, rec)


def _small(d: dict[str, Any] | None) -> dict[str, Any] | None:
    """Keep a client-supplied dict small and flat enough to store."""
    if not d:
        return None
    out: dict[str, Any] = {}
    for k, v in list(d.items())[:40]:
        if isinstance(v, (str, int, float, bool)) or v is None:
            out[str(k)[:80]] = v[:2000] if isinstance(v, str) else v
        elif isinstance(v, list):
            out[str(k)[:80]] = [x for x in v[:50] if isinstance(x, (str, int, float, bool))]
    return out


@router.get("/runs/{run_id}/environment")
def get_run_environment(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    format: Annotated[str, Query(description="requirements | conda | json")] = "requirements",
    trial_id: Annotated[str | None, Query(max_length=36)] = None,
) -> Response:
    """The environment the run trained in, as a lock file you can install from."""
    run, _e, _p = require_run_role(db, user, run_id, "viewer")
    if format not in lock.FORMATS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "repro_format_invalid",
            "format must be requirements, conda or json",
        )
    env = service.environment_for(db, run_id, trial_id)
    if env is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "repro_environment_not_recorded",
            "this run has no recorded environment",
        )
    data = service.environment_dict(env, packages=True) or {}
    data["env_hash"] = env.env_hash
    rec = db.scalar(
        select(ReproRecord).where(
            ReproRecord.run_id == run_id, ReproRecord.environment_id == env.id
        )
    )
    data["image_digest"] = rec.image_digest if rec else None
    body, media, filename = lock.render(data, format, name=f"run-{run.id[:8]}")
    return Response(
        content=body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/runs/{run_id}/reproduce", status_code=status.HTTP_202_ACCEPTED)
def reproduce_run(
    run_id: str,
    body: ReproduceBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Run it again with the same inputs and compare the metrics when it ends."""
    from pycaret_server.runs.dispatch import dispatch_run

    run, experiment, project = require_run_role(db, user, run_id, "editor")
    snap = run.snapshot or {}
    if run.source == "code" or not snap:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "repro_code_run_not_reproducible",
            "a run logged from your own code cannot be re-run by the platform; "
            "use its recorded environment and commit to run it yourself",
        )
    if snap.get("plan") in _NOT_REPRODUCIBLE_PLANS:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "repro_plan_not_reproducible",
            "a setup check trains nothing, so there is nothing to compare",
        )
    if run.status not in ("succeeded", "failed", "cancelled"):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "repro_run_not_finished",
            "the run is still running; reproduce it once it has finished",
        )
    data = service.check_data_unchanged(db, project.workspace_id, run)
    if data["checked"] and not data["match"] and not body.allow_data_change:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "repro_data_changed",
            "the data no longer matches what this run trained on, so the results cannot match. "
            "Reproduce anyway to see how far they move.",
            original=data["original"],
            current=data["current"],
        )
    check_reproduction_quota(db, project.workspace_id)
    env_now = service.current_environment()
    src_env = service.environment_for(db, run_id)
    env_info = {
        "original_env_hash": src_env.env_hash if src_env else None,
        "current_env_hash": env_now["env_hash"],
        "same": bool(src_env and src_env.env_hash == env_now["env_hash"]),
    }
    payload = RunCreate(**service.snapshot_to_payload(snap))
    recipe_source = None
    if snap.get("pipeline_spec_steps") is not None:
        recipe_source = {
            "pipeline_spec_steps": snap["pipeline_spec_steps"],
            "recipe_variants": snap.get("recipe_variants"),
        }
    new_run = dispatch_run(
        db,
        experiment,
        payload,
        user_id=user.id,
        triggered_by="reproduce",
        triggered_by_id=run.id,
        setup_overrides=dict(snap.get("setup_params") or {}),
        recipe_source=recipe_source,
    )
    rep = RunReproduction(
        workspace_id=project.workspace_id,
        source_run_id=run.id,
        new_run_id=new_run.id,
        status="running",
        rtol=body.rtol,
        atol=body.atol,
        request_info={
            "data": data,
            "environment": env_info,
            "forced_data_change": bool(data["checked"] and not data["match"]),
        },
        created_by=user.id,
    )
    db.add(rep)
    db.commit()
    db.refresh(rep)
    return _reproduction_dict(db, rep)


@router.get("/runs/{run_id}/reproductions")
def list_reproductions(
    run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    require_run_role(db, user, run_id, "viewer")
    rows = db.scalars(
        select(RunReproduction)
        .where(RunReproduction.source_run_id == run_id)
        .order_by(RunReproduction.created_at.desc())
        .limit(50)
    ).all()
    return [_reproduction_dict(db, service.refresh_reproduction(db, r)) for r in rows]


@router.get("/reproductions/{reproduction_id}")
def get_reproduction(
    reproduction_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """One reproduction. The comparison is computed the first time it is read after the repeat ends."""
    rep = db.get(RunReproduction, reproduction_id)
    if rep is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "reproduction_not_found", "reproduction not found")
    exp_run = db.get(Run, rep.source_run_id)
    if exp_run is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "reproduction_not_found", "reproduction not found")
    require_run_role(db, user, exp_run.id, "viewer")
    return _reproduction_dict(db, service.refresh_reproduction(db, rep))


__all__ = ["router"]
