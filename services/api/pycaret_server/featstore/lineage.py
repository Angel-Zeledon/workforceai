"""What uses a feature view: training sets, the models trained on them, deployments.

Two paths lead from a view to a deployment:

- **trained on**: view -> training set -> its dataset -> experiments and
  pipeline-builder recipes on that dataset -> runs -> models (pipelines) ->
  deployments serving those models;
- **reads at prediction time**: a deployment's declared feature lookups.

Every version of the view's name is followed (each item says which version).
Edges are also appended to the generic ``lineage`` table when a training set
is built or lookups are saved (see ``record_edge``), so the workspace lineage
graph shows them.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import (
    DataSource,
    Dataset,
    Deployment,
    DeploymentFeatureLookup,
    Experiment,
    FeatureTrainingSet,
    FeatureView,
    Lineage,
    Pipeline,
    PipelineSpec,
    Run,
)

#: Items per list in a lineage answer.
MAX_ITEMS = 200


def record_edge(
    db: Session,
    workspace_id: str,
    source: tuple[str, str],
    target: tuple[str, str],
    relation: str,
    meta: dict[str, Any] | None = None,
) -> None:
    db.add(
        Lineage(
            workspace_id=workspace_id,
            source_kind=source[0],
            source_id=source[1],
            target_kind=target[0],
            target_id=target[1],
            relation=relation,
            metadata_json=meta,
        )
    )


def versions_of(db: Session, view: FeatureView) -> dict[str, int]:
    rows = db.execute(
        select(FeatureView.id, FeatureView.version).where(
            FeatureView.workspace_id == view.workspace_id, FeatureView.name == view.name
        )
    ).all()
    return {r[0]: r[1] for r in rows}


def training_sets_using(db: Session, workspace_id: str, view_ids: set[str]) -> list[FeatureTrainingSet]:
    sets = db.scalars(
        select(FeatureTrainingSet)
        .where(FeatureTrainingSet.workspace_id == workspace_id)
        .order_by(FeatureTrainingSet.created_at.desc())
    ).all()
    return [
        t for t in sets if any((r or {}).get("feature_view_id") in view_ids for r in t.feature_refs or [])
    ]


def lineage(db: Session, view: FeatureView, visible_projects: set[str] | None = None) -> dict[str, Any]:
    """Lineage of ``view``; ``visible_projects`` (``None`` = all) hides other projects' work."""
    versions = versions_of(db, view)
    ids = set(versions)
    sets = training_sets_using(db, view.workspace_id, ids)
    training_sets = []
    for t in sets[:MAX_ITEMS]:
        refs = [r for r in t.feature_refs or [] if r.get("feature_view_id") in ids]
        training_sets.append(
            {
                "id": t.id,
                "name": t.name,
                "versions": sorted({versions[r["feature_view_id"]] for r in refs}),
                "features": sorted({f for r in refs for f in r.get("features") or []}),
                "data_source_id": t.output_data_source_id,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
        )
    ds_ids = {t.output_data_source_id for t in sets if t.output_data_source_id}
    datasets = []
    if ds_ids:
        for ds in db.scalars(select(DataSource).where(DataSource.id.in_(ds_ids))):
            datasets.append({"id": ds.id, "name": ds.name})

    experiments: list[Experiment] = []
    specs: list[PipelineSpec] = []
    if ds_ids:
        experiments = list(
            db.scalars(select(Experiment).where(Experiment.data_source_id.in_(ds_ids))).all()
        )
        dataset_rows = select(Dataset.id).where(Dataset.data_source_id.in_(ds_ids))
        specs = list(
            db.scalars(
                select(PipelineSpec).where(
                    PipelineSpec.dataset_id.in_(dataset_rows), PipelineSpec.deleted_at.is_(None)
                )
            ).all()
        )
    if visible_projects is not None:
        experiments = [e for e in experiments if e.project_id in visible_projects]
        spec_exps = {s.experiment_id for s in specs}
        allowed = set(
            db.scalars(
                select(Experiment.id).where(
                    Experiment.id.in_(spec_exps), Experiment.project_id.in_(visible_projects)
                )
            ).all()
        ) if spec_exps else set()
        specs = [s for s in specs if s.experiment_id in allowed]
    exp_ids = {e.id for e in experiments} | {s.experiment_id for s in specs}
    runs = (
        list(db.scalars(select(Run).where(Run.experiment_id.in_(exp_ids)).order_by(Run.created_at.desc())).all())
        if exp_ids
        else []
    )
    run_ids = {r.id for r in runs}
    pipelines = (
        list(db.scalars(select(Pipeline).where(Pipeline.origin_run_id.in_(run_ids))).all())
        if run_ids
        else []
    )
    pipe_ids = {p.id for p in pipelines}
    trained_deps = (
        list(db.scalars(select(Deployment).where(Deployment.pipeline_id.in_(pipe_ids))).all())
        if pipe_ids
        else []
    )
    lookups = db.scalars(
        select(DeploymentFeatureLookup).where(DeploymentFeatureLookup.feature_view_id.in_(ids))
    ).all()
    deployments: dict[str, dict[str, Any]] = {}
    for d in trained_deps:
        if d.status == "external":
            continue
        deployments[d.id] = {
            "id": d.id,
            "endpoint_slug": d.endpoint_slug,
            "status": d.status,
            "uses": ["trained_on"],
            "features": [],
            "versions": [],
        }
    for lk in lookups:
        d = db.get(Deployment, lk.deployment_id)
        if d is None or d.workspace_id != view.workspace_id:
            continue
        entry = deployments.setdefault(
            d.id,
            {
                "id": d.id,
                "endpoint_slug": d.endpoint_slug,
                "status": d.status,
                "uses": [],
                "features": [],
                "versions": [],
            },
        )
        entry["uses"].append("online_lookup")
        names = [f["name"] for f in view.features]
        entry["features"] = sorted(set(entry["features"]) | set(lk.features or names))
        entry["versions"] = sorted(set(entry["versions"]) | {versions.get(lk.feature_view_id, 0)})
    return {
        "feature_view": view.name,
        "versions": sorted(versions.values()),
        "training_sets": training_sets,
        "datasets": datasets[:MAX_ITEMS],
        "experiments": [
            {"id": e.id, "name": e.name, "project_id": e.project_id} for e in experiments[:MAX_ITEMS]
        ],
        "pipeline_specs": [
            {"id": s.id, "name": s.name, "experiment_id": s.experiment_id} for s in specs[:MAX_ITEMS]
        ],
        "runs": [
            {"id": r.id, "experiment_id": r.experiment_id, "status": r.status} for r in runs[:MAX_ITEMS]
        ],
        "models": [
            {"id": p.id, "name": p.name, "version": p.version, "run_id": p.origin_run_id}
            for p in pipelines[:MAX_ITEMS]
        ],
        "deployments": list(deployments.values())[:MAX_ITEMS],
    }
