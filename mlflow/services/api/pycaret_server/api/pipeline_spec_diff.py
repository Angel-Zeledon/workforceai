"""Pipeline versions, git style: what changed between two versions and how the runs compare.

``GET /pipeline-specs/{a}/diff/{b}`` (viewer) compares two saved versions of
the same pipeline: steps, recipes, models, validation / forecast settings and
the dataset (see ``pycaret_server.pipeline_diff``), and puts the stored best
metric of each version's runs next to it. Nothing is computed or invented:
a version without a finished run says so.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_spec_role
from pycaret_server.api.schemas import PipelineSpecDiffResponse, PipelineSpecDiffSide
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import Dataset, DataSource, PipelineSpec, Run, get_db
from pycaret_server.errors import ApiError
from pycaret_server.pipeline_diff import diff_specs
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.runs.leaderboard import best_leaderboard_row
from pycaret_server.runs.ranking import choose_metric, finite, metric_direction

router = APIRouter(tags=["pipeline-specs"])

#: Runs per version looked at for the results block (newest first).
MAX_RUNS_PER_VERSION = 50


def _side(spec: PipelineSpec) -> PipelineSpecDiffSide:
    return PipelineSpecDiffSide(
        id=spec.id,
        version=spec.version,
        name=spec.name,
        label=spec.label,
        restored_from_version=spec.restored_from_version,
        created_at=spec.created_at,
        created_by=spec.created_by,
        deleted=spec.deleted_at is not None,
    )


def _scored_run(run: Run, task: str | None) -> dict[str, Any] | None:
    """The stored best result of a finished run, or ``None`` when it has none."""
    summary = run.metrics_summary if isinstance(run.metrics_summary, dict) else {}
    best = summary.get("best")
    if not isinstance(best, dict):
        best = best_leaderboard_row(run.leaderboard)
    if not isinstance(best, dict):
        return None
    ranked = summary.get("ranked_by")
    metric = ranked if isinstance(ranked, str) and ranked else choose_metric(task, None, [best])
    if not metric:
        return None
    key = next((k for k in best if isinstance(k, str) and k.lower() == metric.lower()), None)
    value = finite(best.get(key)) if key else None
    if value is None:
        return None
    model = best.get("Model")
    return {
        "run_id": run.id,
        "metric": metric,
        "value": value,
        "model": model if isinstance(model, str) else None,
        "finished_at": run.finished_at,
    }


def _runs_of(db: Session, spec: PipelineSpec, task: str | None) -> tuple[int, list[dict[str, Any]]]:
    runs = list(
        db.scalars(
            select(Run)
            .where(Run.pipeline_spec_id == spec.id, Run.status == "succeeded")
            .order_by(Run.created_at.desc())
            .limit(MAX_RUNS_PER_VERSION)
        )
    )
    scored = [r for r in (_scored_run(run, task) for run in runs) if r is not None]
    return len(runs), scored


def _best_of(scored: list[dict[str, Any]], metric: str, greater: bool) -> dict[str, Any] | None:
    mine = [r for r in scored if r["metric"].lower() == metric.lower()]
    if not mine:
        return None
    return (max if greater else min)(mine, key=lambda r: r["value"])


def compare_results(
    a: tuple[int, list[dict[str, Any]]],
    b: tuple[int, list[dict[str, Any]]],
    task: str | None,
) -> dict[str, Any]:
    """Best stored metric of each side and the delta (only stored numbers)."""
    metric = None
    for _n, scored in (b, a):
        if scored:
            metric = scored[0]["metric"]
            break
    out: dict[str, Any] = {
        "metric": metric,
        "greater_is_better": None,
        "a": None,
        "b": None,
        "delta": None,
        "improved": None,
        "runs_a": a[0],
        "runs_b": b[0],
    }
    if metric is None:
        return out
    greater = metric_direction(metric, task)
    out["greater_is_better"] = greater
    out["a"] = _best_of(a[1], metric, greater)
    out["b"] = _best_of(b[1], metric, greater)
    if out["a"] and out["b"]:
        delta = out["b"]["value"] - out["a"]["value"]
        out["delta"] = delta
        out["improved"] = None if delta == 0 else (delta > 0) == greater
    return out


def _dataset_info(db: Session, dataset_id: str | None) -> dict[str, Any] | None:
    if not dataset_id:
        return None
    row = db.execute(
        select(Dataset.data_source_id, DataSource.name)
        .join(DataSource, DataSource.id == Dataset.data_source_id)
        .where(Dataset.id == dataset_id)
    ).first()
    return {
        "id": dataset_id,
        "data_source_id": row[0] if row else None,
        "name": row[1] if row else None,
    }


@router.get(
    "/pipeline-specs/{a_id}/diff/{b_id}",
    response_model=PipelineSpecDiffResponse,
    summary="Compare two versions of a pipeline",
    description=(
        "What changed from version `a` to version `b` of the same pipeline (steps per column "
        "and parameter, recipe variants, algorithms, validation or forecast settings, dataset), "
        "plus the best stored metric of each version's finished runs and their difference. "
        "Needs the viewer role; a version of another project is a 404, a version of another "
        "pipeline a 422. Soft-deleted versions can be compared. Lists are capped; "
        "`diff.truncated` says when something was cut."
    ),
)
def diff_pipeline_specs(
    a_id: str,
    b_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineSpecDiffResponse:
    # Reads two specs and up to 100 runs: cheap, but not free.
    settings = get_settings()
    enforce_limit(
        request,
        "pipeline-diff",
        str(user.id),
        settings.rate_limit_pipeline_diff,
        settings.rate_limit_pipeline_diff_window_seconds,
    )
    a, exp_a, _p = require_spec_role(db, user, a_id, "viewer", include_deleted=True)
    b, exp_b, _p2 = require_spec_role(db, user, b_id, "viewer", include_deleted=True)
    if a.family_id != b.family_id:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "pipeline_versions_different_family",
            "the two versions belong to different pipelines",
        )
    task = exp_b.task

    def payload(spec: PipelineSpec, target: str | None) -> dict[str, Any]:
        return {
            "steps": spec.steps_json,
            "model_selection": spec.model_selection_json,
            "dataset_id": spec.dataset_id,
            "name": spec.name,
            "target": target,
        }

    diff = diff_specs(payload(a, exp_a.target), payload(b, exp_b.target), task=task)
    if diff["dataset"] is not None:
        diff["dataset"] = {
            "from": _dataset_info(db, diff["dataset"]["from"]),
            "to": _dataset_info(db, diff["dataset"]["to"]),
        }
    results = compare_results(_runs_of(db, a, task), _runs_of(db, b, task), task)
    return PipelineSpecDiffResponse(a=_side(a), b=_side(b), task=task, diff=diff, results=results)
